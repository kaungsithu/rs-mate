"""SQL-generation tests: assert the exact DDL/DCL the model layer emits.

These replace the old hasattr-only "structure" tests. A recording
FakeRedshift captures statements, so a regression in generated SQL --
the thing that actually runs against a customer's cluster -- fails here.
"""
import pytest

from fakes import FakeRedshift
from redshift.group import RedshiftGroup
from redshift.role import RedshiftRole
from redshift.user import RedshiftUser


def make_user(**kw):
    defaults = dict(user_name="alice", user_id=101, super_user=False)
    defaults.update(kw)
    return RedshiftUser(**defaults)


@pytest.mark.unit
class TestUserDDL:
    def test_create_user_basic(self, fake_rs):
        fake_rs.responses = {"pg_user_info": [
            ("alice", 101, False, False, False, None, None, 0)]}
        result = RedshiftUser.create_user(
            make_user(password="S3cret!Pass"), fake_rs)
        assert result is not None and result.user_name == "alice"
        assert fake_rs.commands == [
            "CREATE USER alice PASSWORD 'S3cret!Pass' "
            "NOCREATEUSER NOCREATEDB;"]

    def test_create_user_with_options(self, fake_rs):
        fake_rs.responses = {"pg_user_info": [
            ("alice", 101, True, True, False, None, None, 5)]}
        RedshiftUser.create_user(make_user(
            password="S3cret!Pass", super_user=True, can_create_db=True,
            connection_limit=5, session_timeout=1800,
            syslog_access="UNRESTRICTED", password_expiry="2027-01-01",
        ), fake_rs)
        assert fake_rs.commands == [
            "CREATE USER alice PASSWORD 'S3cret!Pass' CREATEUSER CREATEDB "
            "CONNECTION LIMIT 5 SESSION TIMEOUT 1800 "
            "SYSLOG ACCESS UNRESTRICTED VALID UNTIL '2027-01-01';"]

    def test_create_user_password_quote_escaped(self, fake_rs):
        fake_rs.responses = {"pg_user_info": [
            ("alice", 101, False, False, False, None, None, 0)]}
        RedshiftUser.create_user(make_user(password="it's"), fake_rs)
        assert "'it''s'" in fake_rs.commands[0]

    def test_create_user_rejects_injection_name(self, fake_rs):
        result = RedshiftUser.create_user(
            make_user(user_name="alice; DROP USER bob", password="x"),
            fake_rs)
        assert result is None
        assert fake_rs.commands == []

    def test_delete_user(self, fake_rs):
        assert make_user().delete(fake_rs) is True
        assert fake_rs.commands == ["DROP USER alice;"]

    def test_alter_user_no_changes(self):
        assert RedshiftUser.get_alt_user_sql(
            make_user(), make_user()) == ""

    def test_alter_user_changes(self):
        sql = RedshiftUser.get_alt_user_sql(
            make_user(),
            make_user(super_user=True, can_create_db=True,
                      connection_limit=10, session_timeout=600))
        assert sql == ("ALTER USER alice CREATEUSER CREATEDB "
                       "CONNECTION LIMIT 10 SESSION TIMEOUT 600;")

    def test_alter_user_clear_expiry_and_limits(self):
        sql = RedshiftUser.get_alt_user_sql(
            make_user(password_expiry="2027-01-01", connection_limit=5,
                      session_timeout=60),
            make_user(password_expiry=None, connection_limit=0,
                      session_timeout=0))
        assert sql == ("ALTER USER alice VALID UNTIL 'infinity' "
                       "CONNECTION LIMIT UNLIMITED RESET SESSION TIMEOUT;")

    def test_alter_user_id_mismatch_raises(self):
        with pytest.raises(ValueError):
            RedshiftUser.get_alt_user_sql(
                make_user(), make_user(user_id=999))

    def test_save_groups_sqls(self):
        sqls = RedshiftUser.get_save_groups_sqls(
            "alice", ["g_old", "g_keep"], ["g_keep", "g_new"])
        assert sorted(sqls) == [
            "ALTER GROUP g_new ADD USER alice;",
            "ALTER GROUP g_old DROP USER alice;",
        ]

    def test_save_roles_sqls(self):
        sqls = RedshiftUser.get_save_roles_sqls(
            "alice", ["r_old"], ["r_new"])
        assert sorted(sqls) == [
            "GRANT ROLE r_new TO alice;",
            "REVOKE ROLE r_old FROM alice;",
        ]

    def test_grant_revoke_table_privilege(self, fake_rs):
        user = make_user()
        assert user.grant_privilege(
            "sales", "orders", "TABLE", "SELECT", fake_rs) is True
        assert user.revoke_privilege(
            "sales", "orders", "TABLE", "SELECT", fake_rs) is True
        assert fake_rs.commands == [
            "GRANT SELECT ON sales.orders TO alice;",
            "REVOKE SELECT ON sales.orders FROM alice;",
        ]
        assert user.privileges == []

    def test_grant_function_and_schema_privilege(self, fake_rs):
        user = make_user()
        user.grant_privilege("sales", "calc_tax", "FUNCTION",
                             "EXECUTE", fake_rs)
        user.grant_privilege("sales", "sales", "SCHEMA", "USAGE", fake_rs)
        assert fake_rs.commands == [
            "GRANT EXECUTE ON FUNCTION sales.calc_tax TO alice;",
            "GRANT USAGE ON SCHEMA sales TO alice;",
        ]

    def test_grant_rejects_injection(self, fake_rs):
        user = make_user()
        assert user.grant_privilege(
            "sales; DROP TABLE x", "orders", "TABLE", "SELECT",
            fake_rs) is False
        assert fake_rs.commands == []

    def test_get_all_maps_rows(self, fake_rs):
        fake_rs.responses = {"pg_user_info": [
            (101, "alice", False, True, False, None, None, 0),
            (102, "bob", True, False, False, None, None, 0),
        ]}
        users = RedshiftUser.get_all(fake_rs)
        assert [u.user_name for u in users] == ["alice", "bob"]
        assert users[1].super_user is True

    def test_get_all_roles_no_stray_args(self, fake_rs):
        fake_rs.responses = {"svv_roles": [(201, "analysts", "admin")]}
        assert RedshiftUser.get_all_roles(fake_rs) == ["analysts"]
        # Regression: this used to pass the connection object as query args.
        assert fake_rs.queries[0][1] is None


@pytest.mark.unit
class TestRoleDDL:
    def test_create_and_delete_role(self, fake_rs):
        role = RedshiftRole.create_role("analysts", fake_rs)
        assert role.role_name == "analysts"
        assert role.delete(fake_rs) is True
        assert fake_rs.commands == [
            "CREATE ROLE analysts;", "DROP ROLE analysts;"]

    def test_delete_role_with_users_refused(self, fake_rs):
        role = RedshiftRole(role_name="analysts", users={"alice"})
        assert role.delete(fake_rs) is False
        assert fake_rs.commands == []

    def test_nested_role_grant_revoke(self, fake_rs):
        role = RedshiftRole(role_name="analysts")
        assert role.add_nested_role("readonly", fake_rs) is True
        assert role.nested_roles == {"readonly"}
        assert role.remove_nested_role("readonly", fake_rs) is True
        assert role.nested_roles == set()
        assert fake_rs.commands == [
            "GRANT ROLE readonly TO ROLE analysts;",
            "REVOKE ROLE readonly FROM ROLE analysts;",
        ]

    def test_grant_revoke_role_privilege(self, fake_rs):
        role = RedshiftRole(role_name="analysts")
        role.grant_privilege("sales", "orders", "TABLE", "SELECT", fake_rs)
        role.revoke_privilege("sales", "orders", "TABLE", "SELECT", fake_rs)
        assert fake_rs.commands == [
            "GRANT SELECT ON sales.orders TO ROLE analysts;",
            "REVOKE SELECT ON sales.orders FROM ROLE analysts;",
        ]

    def test_create_role_rejects_injection(self, fake_rs):
        assert RedshiftRole.create_role(
            "x; DROP ROLE y", fake_rs) is None
        assert fake_rs.commands == []

    def test_get_all_maps_rows(self, fake_rs):
        fake_rs.responses = {"svv_roles": [
            (201, "analysts", "admin"), (202, "engineers", "admin")]}
        roles = RedshiftRole.get_all(fake_rs)
        assert [(r.role_id, r.role_name) for r in roles] == [
            (201, "analysts"), (202, "engineers")]


@pytest.mark.unit
class TestGroupDDL:
    def test_create_and_delete_group(self, fake_rs):
        group = RedshiftGroup.create_group("group_analytics", fake_rs)
        assert group.delete(fake_rs) is True
        assert fake_rs.commands == [
            "CREATE GROUP group_analytics;",
            "DROP GROUP group_analytics;",
        ]

    def test_add_remove_user(self, fake_rs):
        group = RedshiftGroup(group_name="group_analytics")
        assert group.add_user("alice", fake_rs) is True
        assert group.users == {"alice"}
        assert group.remove_user("alice", fake_rs) is True
        assert group.users == set()
        assert fake_rs.commands == [
            "ALTER GROUP group_analytics ADD USER alice;",
            "ALTER GROUP group_analytics DROP USER alice;",
        ]

    def test_update_users_diff(self):
        fake = FakeRedshift(responses={"pg_group": [("alice",), ("bob",)]})
        group = RedshiftGroup(group_name="group_analytics",
                              users={"alice", "bob"})
        assert group.update_users({"bob", "carol"}, fake) is True
        assert sorted(fake.commands) == [
            "ALTER GROUP group_analytics ADD USER carol;",
            "ALTER GROUP group_analytics DROP USER alice;",
        ]

    def test_get_all_maps_rows(self, fake_rs):
        fake_rs.responses = {"pg_group": [("g_one",), ("g_two",)]}
        groups = RedshiftGroup.get_all(fake_rs)
        assert [g.group_name for g in groups] == ["g_one", "g_two"]
