"""Milestones 4-5: core-loop hardening + missing admin features.

Exact-SQL tests for password reset, bulk grant/revoke and default
privileges; honest-error surfacing (rs.last_error, no print-swallow);
groups/roles save independence; select-widget and confirmation
helpers; UI rendering of the new sections.
"""
import pytest

from fakes import FakeRedshift
from redshift.privilege import (
    apply_bulk_privilege, apply_default_privileges, bulk_privilege_sql,
    default_privileges_sql, get_default_privileges, grantee_clause,
)
from redshift.role import RedshiftRole
from redshift.user import RedshiftUser


def make_user(**kw):
    defaults = dict(user_name="alice", user_id=101, super_user=False)
    defaults.update(kw)
    return RedshiftUser(**defaults)


# ---------------- Password reset ----------------

@pytest.mark.unit
class TestPasswordReset:
    def test_exact_sql(self, fake_rs):
        assert make_user().reset_password("Str0ngPass", fake_rs) is True
        assert fake_rs.commands == [
            "ALTER USER alice PASSWORD 'Str0ngPass';"]

    def test_quote_escaped(self, fake_rs):
        assert make_user().reset_password("Str0ng'Pass", fake_rs) is True
        assert "'Str0ng''Pass'" in fake_rs.commands[0]

    @pytest.mark.parametrize("bad", [
        "", "short1A", "alllowercase1", "ALLUPPERCASE1",
        "NoDigitsHere", "alice", "A1" + "x" * 70,
    ])
    def test_weak_passwords_rejected_no_sql(self, fake_rs, bad):
        # 'alice' also fails length/case; username rule tested below
        assert make_user().reset_password(bad, fake_rs) is False
        assert fake_rs.commands == []
        assert fake_rs.last_error  # reason surfaced, not swallowed

    def test_password_cannot_be_username(self):
        with pytest.raises(ValueError, match="username"):
            RedshiftUser.validate_new_password("Alice123", "alice123")

    def test_system_user_reset_rejected(self, fake_rs):
        u = make_user(user_id=1, user_name="rdsdb")
        assert u.reset_password("Str0ngPass", fake_rs) is False
        assert fake_rs.commands == []

    def test_db_failure_surfaces_error(self):
        fake = FakeRedshift(cmd_result=False)
        assert make_user().reset_password("Str0ngPass", fake) is False
        assert "fake command failure" in fake.last_error


# ---------------- Bulk privileges ----------------

@pytest.mark.unit
class TestBulkPrivileges:
    @pytest.mark.parametrize("args,expected", [
        (("GRANT", "SELECT", "ALL_TABLES", "sales", "USER", "alice"),
         "GRANT SELECT ON ALL TABLES IN SCHEMA sales TO alice;"),
        (("REVOKE", "DELETE", "ALL_TABLES", "sales", "ROLE", "analysts"),
         "REVOKE DELETE ON ALL TABLES IN SCHEMA sales FROM ROLE analysts;"),
        (("GRANT", "USAGE", "SCHEMA", "sales", "GROUP", "grp_sales"),
         "GRANT USAGE ON SCHEMA sales TO GROUP grp_sales;"),
        (("GRANT", "ALL", "SCHEMA", "sales", "USER", "alice"),
         "GRANT ALL ON SCHEMA sales TO alice;"),
        (("grant", "select", "all_tables", "sales", "user", "alice"),
         "GRANT SELECT ON ALL TABLES IN SCHEMA sales TO alice;"),
    ])
    def test_exact_sql(self, args, expected):
        assert bulk_privilege_sql(*args) == expected

    @pytest.mark.parametrize("args", [
        ("GRANT", "USAGE", "ALL_TABLES", "sales", "USER", "alice"),
        ("GRANT", "SELECT", "SCHEMA", "sales", "USER", "alice"),
        ("GRANT", "EXECUTE", "ALL_TABLES", "sales", "USER", "alice"),
        ("DROP", "SELECT", "ALL_TABLES", "sales", "USER", "alice"),
        ("GRANT", "SELECT", "DATABASE", "sales", "USER", "alice"),
        ("GRANT", "SELECT", "ALL_TABLES", "sales; DROP", "USER", "alice"),
        ("GRANT", "SELECT", "ALL_TABLES", "sales", "PUBLIC", "alice"),
        ("GRANT", "SELECT", "ALL_TABLES", "sales", "USER", "rdsdb"),
        ("GRANT", "SELECT", "ALL_TABLES", "sales", "ROLE", "sys:monitor"),
    ])
    def test_invalid_rejected(self, args):
        with pytest.raises(ValueError):
            bulk_privilege_sql(*args)

    def test_apply_records_error_no_sql_on_invalid(self, fake_rs):
        assert apply_bulk_privilege(
            fake_rs, "GRANT", "USAGE", "ALL_TABLES", "sales",
            "USER", "alice") is False
        assert fake_rs.commands == []
        assert "privilege_type" in fake_rs.last_error

    def test_apply_success(self, fake_rs):
        assert apply_bulk_privilege(
            fake_rs, "GRANT", "SELECT", "ALL_TABLES", "sales",
            "ROLE", "analysts") is True
        assert fake_rs.commands == [
            "GRANT SELECT ON ALL TABLES IN SCHEMA sales "
            "TO ROLE analysts;"]


# ---------------- Default privileges ----------------

@pytest.mark.unit
class TestDefaultPrivileges:
    @pytest.mark.parametrize("kwargs,expected", [
        (dict(action="GRANT", privilege="SELECT", schema_name="sales",
              grantee_type="USER", grantee_name="alice",
              owner_name="etl"),
         "ALTER DEFAULT PRIVILEGES FOR USER etl IN SCHEMA sales "
         "GRANT SELECT ON TABLES TO alice;"),
        (dict(action="REVOKE", privilege="SELECT", schema_name="sales",
              grantee_type="ROLE", grantee_name="analysts",
              owner_type="ROLE", owner_name="etl_role"),
         "ALTER DEFAULT PRIVILEGES FOR ROLE etl_role IN SCHEMA sales "
         "REVOKE SELECT ON TABLES FROM ROLE analysts;"),
        (dict(action="GRANT", privilege="EXECUTE", schema_name="sales",
              grantee_type="GROUP", grantee_name="grp_sales",
              object_kind="FUNCTIONS"),
         "ALTER DEFAULT PRIVILEGES IN SCHEMA sales "
         "GRANT EXECUTE ON FUNCTIONS TO GROUP grp_sales;"),
        (dict(action="GRANT", privilege="ALL", schema_name="sales",
              grantee_type="USER", grantee_name="alice",
              object_kind="PROCEDURES", owner_name="etl"),
         "ALTER DEFAULT PRIVILEGES FOR USER etl IN SCHEMA sales "
         "GRANT ALL ON PROCEDURES TO alice;"),
    ])
    def test_exact_sql(self, kwargs, expected):
        assert default_privileges_sql(**kwargs) == expected

    @pytest.mark.parametrize("kwargs", [
        dict(action="GRANT", privilege="EXECUTE", schema_name="sales",
             grantee_type="USER", grantee_name="alice",
             object_kind="TABLES"),
        dict(action="GRANT", privilege="SELECT", schema_name="sales",
             grantee_type="USER", grantee_name="alice",
             object_kind="FUNCTIONS"),
        dict(action="GRANT", privilege="SELECT", schema_name="sales",
             grantee_type="USER", grantee_name="alice",
             owner_type="GROUP", owner_name="etl"),
        dict(action="GRANT", privilege="SELECT", schema_name="sales",
             grantee_type="USER", grantee_name="alice",
             owner_name="rdsdb"),
        dict(action="GRANT", privilege="SELECT", schema_name="sales",
             grantee_type="USER", grantee_name="alice",
             object_kind="SEQUENCES"),
    ])
    def test_invalid_rejected(self, kwargs):
        with pytest.raises(ValueError):
            default_privileges_sql(**kwargs)

    def test_apply_and_list(self, fake_rs):
        assert apply_default_privileges(
            fake_rs, "GRANT", "SELECT", "sales", "USER", "alice",
            owner_name="etl") is True
        fake_rs.responses = {"svv_default_privileges": [
            ("sales", "etl", "alice", "user", "SELECT", False)]}
        rows = get_default_privileges(fake_rs, "alice")
        assert rows == [{
            "schema_name": "sales", "owner_name": "etl",
            "grantee_name": "alice", "grantee_type": "user",
            "privilege_type": "SELECT", "admin_option": False}]
        assert fake_rs.queries[-1][1] == ("alice",)

    def test_grantee_clause(self):
        assert grantee_clause("USER", "alice") == "alice"
        assert grantee_clause("ROLE", "analysts") == "ROLE analysts"
        assert grantee_clause("GROUP", "grp") == "GROUP grp"


# ---------------- Core-loop hardening ----------------

@pytest.mark.unit
class TestCoreLoopHardening:
    def test_groups_and_roles_save_independently(self):
        # Saving groups must not emit role SQL and vice versa, even
        # when the other section has unsaved edits in the session user.
        fake = FakeRedshift(responses={
            "pg_group": [("g_old",)],
            "svv_user_grants": [("r_old",)],
        })
        user = make_user(groups=["g_new"], roles=["r_new"])
        assert user.save_groups(fake) is True
        assert sorted(fake.commands) == [
            "ALTER GROUP g_new ADD USER alice;",
            "ALTER GROUP g_old DROP USER alice;",
        ]
        fake.commands.clear()
        assert user.save_roles(fake) is True
        assert sorted(fake.commands) == [
            "GRANT ROLE r_new TO alice;",
            "REVOKE ROLE r_old FROM alice;",
        ]

    def test_save_sqls_empty_and_deterministic(self):
        assert RedshiftUser.get_save_groups_sqls(
            "alice", ["g1"], {"g1"}) == []
        assert RedshiftUser.get_save_roles_sqls("alice", [], []) == []
        assert RedshiftUser.get_save_roles_sqls(
            "alice", [], ["r2", "r1"]) == [
            "GRANT ROLE r1 TO alice;", "GRANT ROLE r2 TO alice;"]

    def test_update_no_changes_sends_no_sql(self):
        fake = FakeRedshift(responses={"pg_user_info": [
            ("alice", 101, False, False, False, None, None, 0)]})
        assert make_user().update(fake) is True
        assert fake.commands == []

    def test_update_missing_user_honest_error(self):
        fake = FakeRedshift(responses={"pg_user_info": []})
        assert make_user().update(fake) is False
        assert "not found" in fake.last_error
        assert fake.commands == []

    def test_grant_failure_surfaces_db_error(self):
        fake = FakeRedshift(cmd_result=False)
        assert make_user().grant_privilege(
            "sales", "orders", "TABLE", "SELECT", fake) is False
        assert "fake command failure" in fake.last_error

    def test_validation_error_surfaces_reason(self, fake_rs):
        assert make_user().grant_privilege(
            "sales; DROP", "orders", "TABLE", "SELECT", fake_rs) is False
        assert "Invalid identifier" in fake_rs.last_error

    def test_delete_role_with_users_reason(self, fake_rs):
        role = RedshiftRole(role_name="analysts", users={"alice", "bob"})
        assert role.delete(fake_rs) is False
        assert "2 user(s)" in fake_rs.last_error
        assert fake_rs.commands == []

    def test_selected_helper(self):
        import app as appmod
        assert appmod._selected({"k": ["first", "chosen"]}, "k") == "chosen"
        assert appmod._selected({"k": "plain"}, "k") == "plain"
        # Regression: plain string must not become its 2nd character
        assert appmod._selected({"k": "group_analytics"}, "k") \
            == "group_analytics"
        assert appmod._selected({"k": ["only"]}, "k") == "only"
        assert appmod._selected({"k": []}, "k") is None
        assert appmod._selected({}, "k") is None

    def test_confirmed_helper(self):
        import app as appmod
        assert appmod._confirmed({"confirm_action": "yes"})
        assert not appmod._confirmed({})
        assert not appmod._confirmed({"confirm_action": "no"})

    def test_grantee_matches_session(self):
        import app as appmod
        from helpers.session_helper import set_role, set_user
        session = {}
        set_user(session, make_user())
        assert appmod._grantee_matches_session(
            session, {"grantee_type": "USER", "grantee_name": "alice"})
        assert not appmod._grantee_matches_session(
            session, {"grantee_type": "USER", "grantee_name": "bob"})
        set_role(session, RedshiftRole(role_name="analysts"))
        assert appmod._grantee_matches_session(
            session, {"grantee_type": "ROLE",
                      "grantee_name": "analysts"})
        assert not appmod._grantee_matches_session(
            session, {"grantee_type": "GROUP",
                      "grantee_name": "analysts"})

    def test_new_sections_render_with_confirmations(self):
        from components.user import mk_user_form
        from components.role import mk_role_form
        html = str(mk_user_form(
            make_user(groups=[], roles=[]), [], [], ["sales"],
            {"sales": {"tables": [], "views": [], "functions": [],
                       "procedures": []}},
            default_privileges=[]))
        for needle in ("Reset Password", "Bulk Privileges",
                       "Default Privileges", "confirm_action",
                       "hx-confirm", "/user/reset-password",
                       "/privileges/bulk", "/privileges/default"):
            assert needle in html, needle
        html = str(mk_role_form(
            RedshiftRole(role_name="analysts"), [], ["sales"],
            {"sales": {"tables": [], "views": [], "functions": [],
                       "procedures": []}},
            default_privileges=[{
                "schema_name": "sales", "owner_name": "etl",
                "privilege_type": "SELECT", "admin_option": False}]))
        assert "Bulk Privileges" in html
        assert "etl" in html  # current default privileges listed

    def test_delete_routes_require_confirmation(self):
        # Without ?confirm=delete the handler refuses before touching
        # the DB (no connection in session, yet no 500).
        import re
        from starlette.testclient import TestClient
        import app as appmod
        client = TestClient(appmod.app, raise_server_exceptions=False)
        r = client.get("/")
        token = re.search(r'name="csrf-token" content="([^"]+)"',
                          r.text).group(1)
        for path in ("/user/101", "/role/analysts", "/group/grp"):
            r = client.delete(path, headers={"X-CSRF-Token": token})
            assert r.status_code == 200, (path, r.status_code)

    def test_bulk_route_requires_confirmation(self):
        import re
        from starlette.testclient import TestClient
        import app as appmod
        client = TestClient(appmod.app, raise_server_exceptions=False)
        r = client.get("/")
        token = re.search(r'name="csrf-token" content="([^"]+)"',
                          r.text).group(1)
        r = client.post("/privileges/bulk",
                        data={"action": "REVOKE"},
                        headers={"X-CSRF-Token": token})
        assert r.status_code == 200
        r = client.post("/user/reset-password",
                        data={"new_password": "Str0ngPass",
                              "confirm_password": "Str0ngPass"},
                        headers={"X-CSRF-Token": token})
        assert r.status_code == 200
