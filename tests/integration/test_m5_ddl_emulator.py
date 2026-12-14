"""Milestone 4-5 DDL executed against the Postgres emulator.

The emulator is plain Postgres, so only the PG-compatible subset of
Redshift DDL can execute here (GRANT ROLE ... TO ROLE, SVV views etc.
are covered by exact-SQL unit tests instead). What runs here proves
the generated statements are real, executable DCL -- bulk grant/revoke,
default privileges taking effect on future tables, password reset,
and the group-membership core loop.
"""
import pytest

from redshift.privilege import bulk_privilege_sql, default_privileges_sql
from redshift.user import RedshiftUser


def _exec(conn, *statements):
    cur = conn.cursor()
    for stmt in statements:
        cur.execute(stmt)
    cur.close()


def _scalar(conn, query, args=()):
    cur = conn.cursor()
    cur.execute(query, args)
    val = cur.fetchone()[0]
    cur.close()
    return val


@pytest.mark.integration
def test_bulk_grant_revoke_all_tables(seeded_db):
    _exec(seeded_db,
          "CREATE SCHEMA m5_sales",
          "CREATE TABLE m5_sales.orders (id int)",
          "CREATE TABLE m5_sales.items (id int)",
          "CREATE ROLE m5_alice")
    _exec(seeded_db, bulk_privilege_sql(
        "GRANT", "SELECT", "ALL_TABLES", "m5_sales", "USER", "m5_alice"))
    assert _scalar(seeded_db,
                   "SELECT has_table_privilege('m5_alice', "
                   "'m5_sales.orders', 'SELECT')")
    assert _scalar(seeded_db,
                   "SELECT has_table_privilege('m5_alice', "
                   "'m5_sales.items', 'SELECT')")
    _exec(seeded_db, bulk_privilege_sql(
        "REVOKE", "SELECT", "ALL_TABLES", "m5_sales", "USER", "m5_alice"))
    assert not _scalar(seeded_db,
                       "SELECT has_table_privilege('m5_alice', "
                       "'m5_sales.orders', 'SELECT')")


@pytest.mark.integration
def test_bulk_schema_usage(seeded_db):
    _exec(seeded_db,
          "CREATE SCHEMA m5_sales",
          "CREATE ROLE m5_alice",
          "REVOKE ALL ON SCHEMA m5_sales FROM PUBLIC")
    _exec(seeded_db, bulk_privilege_sql(
        "GRANT", "USAGE", "SCHEMA", "m5_sales", "USER", "m5_alice"))
    assert _scalar(seeded_db,
                   "SELECT has_schema_privilege('m5_alice', "
                   "'m5_sales', 'USAGE')")


@pytest.mark.integration
def test_default_privileges_apply_to_future_tables(seeded_db):
    # Postgres spells the owner clause FOR ROLE (Redshift also allows
    # FOR USER; that variant is exact-SQL unit-tested).
    _exec(seeded_db,
          "CREATE SCHEMA m5_sales",
          "CREATE ROLE m5_etl",
          "CREATE ROLE m5_alice",
          "GRANT ALL ON SCHEMA m5_sales TO m5_etl")
    _exec(seeded_db, default_privileges_sql(
        "GRANT", "SELECT", "m5_sales", "USER", "m5_alice",
        owner_type="ROLE", owner_name="m5_etl"))
    _exec(seeded_db,
          "SET ROLE m5_etl",
          "CREATE TABLE m5_sales.future_orders (id int)",
          "RESET ROLE")
    assert _scalar(seeded_db,
                   "SELECT has_table_privilege('m5_alice', "
                   "'m5_sales.future_orders', 'SELECT')")
    # Revoke stops it applying to tables created afterwards.
    _exec(seeded_db, default_privileges_sql(
        "REVOKE", "SELECT", "m5_sales", "USER", "m5_alice",
        owner_type="ROLE", owner_name="m5_etl"))
    _exec(seeded_db,
          "SET ROLE m5_etl",
          "CREATE TABLE m5_sales.later_orders (id int)",
          "RESET ROLE")
    assert not _scalar(seeded_db,
                       "SELECT has_table_privilege('m5_alice', "
                       "'m5_sales.later_orders', 'SELECT')")


@pytest.mark.integration
def test_password_reset_executes(seeded_db):
    _exec(seeded_db, "CREATE USER m5_bob PASSWORD 'OldPass123'")
    before = _scalar(seeded_db,
                     "SELECT rolpassword FROM pg_authid "
                     "WHERE rolname = 'm5_bob'")
    _exec(seeded_db,
          RedshiftUser.get_reset_password_sql("m5_bob", "NewPass456"))
    after = _scalar(seeded_db,
                    "SELECT rolpassword FROM pg_authid "
                    "WHERE rolname = 'm5_bob'")
    assert before and after and before != after


@pytest.mark.integration
def test_group_membership_core_loop(seeded_db):
    # CREATE GROUP / ALTER GROUP ... ADD|DROP USER are PG-compatible.
    _exec(seeded_db,
          "CREATE USER m5_carol PASSWORD 'CarolPass1'",
          "CREATE GROUP m5_grp",
          "ALTER GROUP m5_grp ADD USER m5_carol")
    assert _scalar(seeded_db,
                   "SELECT pg_has_role('m5_carol', 'm5_grp', 'MEMBER')")
    _exec(seeded_db, "ALTER GROUP m5_grp DROP USER m5_carol")
    assert not _scalar(seeded_db,
                       "SELECT pg_has_role('m5_carol', 'm5_grp', "
                       "'MEMBER')")
