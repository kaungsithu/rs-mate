"""Sanitizer, session round-trip, Fernet key handling, and pool tests."""
import os

import pytest
from cryptography.fernet import Fernet

from helpers.session_helper import (
    get_group, get_role, get_rs, get_user,
    set_group, set_role, set_rs, set_user,
)
from redshift import database as db_module
from redshift.database import Redshift, close_all_pools
from redshift.group import RedshiftGroup
from redshift.role import RedshiftRole
from redshift.sanitize import escape_literal, validate_identifier
from redshift.user import RedshiftUser


@pytest.mark.unit
class TestSanitize:
    @pytest.mark.parametrize("name", ["alice", "_tmp", "A1_b2", "a" * 127])
    def test_valid_identifiers(self, name):
        assert validate_identifier(name) == name

    @pytest.mark.parametrize("name", [
        "", "1alice", "alice bob", "alice;DROP", "alice-bob",
        "alice.bob", "a" * 128, "alice'", None, 123,
    ])
    def test_invalid_identifiers_rejected(self, name):
        with pytest.raises(ValueError):
            validate_identifier(name)

    def test_escape_literal(self):
        assert escape_literal("plain") == "'plain'"
        assert escape_literal("it's") == "'it''s'"

    def test_escape_literal_null_byte_rejected(self):
        with pytest.raises(ValueError):
            escape_literal("a\0b")


@pytest.mark.unit
class TestSessionRoundTrip:
    def test_rs_round_trip_encrypted(self, session_dict):
        rs = Redshift(host="cluster.example", port=5439, name="dev",
                      user="admin", pwd="topsecret")
        set_rs(session_dict, rs)
        # Password must not sit in the session in plain text.
        assert "topsecret" not in str(session_dict.values())
        loaded = get_rs(session_dict)
        assert loaded.host == "cluster.example"
        assert loaded.name == "dev"
        assert loaded.user == "admin"
        assert loaded.pwd == "topsecret"

    def test_get_rs_empty_session(self, session_dict):
        assert get_rs(session_dict) is None

    def test_user_round_trip(self, session_dict):
        set_user(session_dict, RedshiftUser(
            user_name="alice", user_id=101, super_user=False,
            groups=["g_one"], roles=["analysts"]))
        user = get_user(session_dict)
        assert user.user_name == "alice"
        assert user.groups == ["g_one"]

    def test_role_round_trip_with_sets(self, session_dict):
        # Regression: sets used to fail JSON serialization silently.
        set_role(session_dict, RedshiftRole(
            role_name="analysts", nested_roles={"readonly"},
            users={"alice", "bob"}))
        role = get_role(session_dict)
        assert role.nested_roles == {"readonly"}
        assert role.users == {"alice", "bob"}

    def test_group_round_trip_with_sets(self, session_dict):
        set_group(session_dict, RedshiftGroup(
            group_name="group_analytics", users={"alice"}))
        group = get_group(session_dict)
        assert group.users == {"alice"}


@pytest.mark.unit
class TestFernetKeyHandling:
    def test_standard_fernet_key_from_env(self, monkeypatch):
        # .env.example tells users to generate exactly this form.
        monkeypatch.setenv("RSMATE_FERNET_KEY",
                           Fernet.generate_key().decode())
        rs = Redshift(host="h", user="u", pwd="p")
        session = {}
        rs.store_db_info(session)
        assert Redshift.load_db_info(session).pwd == "p"

    def test_legacy_hex_key_from_env(self, monkeypatch):
        monkeypatch.setenv("RSMATE_FERNET_KEY",
                           Fernet.generate_key().hex())
        rs = Redshift(host="h", user="u", pwd="p")
        session = {}
        rs.store_db_info(session)
        assert Redshift.load_db_info(session).pwd == "p"

    def test_empty_env_key_autogenerates(self, monkeypatch):
        monkeypatch.setenv("RSMATE_FERNET_KEY", "")
        assert Redshift.get_fernet() is not None
        assert os.environ["RSMATE_FERNET_KEY"]


class _FakeCursor:
    rowcount = -1

    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, query, args=None):
        self.conn.executed.append(query)
        if self.conn.fail_next:
            self.conn.fail_next = False
            raise RuntimeError("boom")

    def fetchall(self):
        return [(1,)]


class _FakeConn:
    def __init__(self):
        self.executed = []
        self.fail_next = False
        self.closed = False
        self.commits = 0

    def cursor(self):
        return _FakeCursor(self)

    def commit(self):
        self.commits += 1

    def rollback(self):
        pass

    def close(self):
        self.closed = True


@pytest.mark.unit
class TestConnectionPool:
    """Perf regression guard: many queries must reuse few connections.

    The old code opened a new connection per query (~40 per detail page);
    with tons of users/tables that was the headline slowness.
    """

    @pytest.fixture(autouse=True)
    def fake_connector(self, monkeypatch):
        self.opened = []

        def connect(**kwargs):
            conn = _FakeConn()
            self.opened.append(conn)
            return conn

        monkeypatch.setattr(db_module.redshift_connector,
                            "connect", connect)
        close_all_pools()
        yield
        close_all_pools()

    def _rs(self):
        return Redshift(host="h", port=5439, name="dev",
                        user="admin", pwd="p")

    def test_queries_reuse_one_connection(self):
        rs = self._rs()
        for _ in range(40):
            assert rs.execute_query("SELECT 1") == [(1,)]
        assert len(self.opened) == 1

    def test_commands_reuse_and_commit(self):
        rs = self._rs()
        assert rs.execute_cmd("CREATE ROLE x;") is True
        assert rs.execute_cmd("DROP ROLE x;") is True
        assert len(self.opened) == 1
        assert self.opened[0].commits == 2

    def test_failed_connection_discarded(self):
        rs = self._rs()
        assert rs.execute_query("SELECT 1") == [(1,)]
        self.opened[0].fail_next = True
        assert rs.execute_query("SELECT 1") is None
        assert self.opened[0].closed is True
        # Next query gets a fresh connection and works.
        assert rs.execute_query("SELECT 1") == [(1,)]
        assert len(self.opened) == 2
