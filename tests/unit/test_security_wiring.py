"""Milestone 3: security wiring tests.

Covers CSRF + session expiry actually enforced by app.py (via
TestClient), DDL validation allowlists, server-side system-user/role
guards, and the SSL connect option. No database needed: FakeRedshift
records statements, and rejection must happen before any SQL is sent.
"""
import re
import time

import pytest
from starlette.testclient import TestClient

import middleware
from middleware import (
    check_session_expiry, get_csrf_token, init_session, touch_session,
    validate_csrf_token,
)
from redshift.database import Redshift
from redshift.group import RedshiftGroup
from redshift.role import RedshiftRole
from redshift.sanitize import (
    is_system_role, is_system_user, validate_choice, validate_int,
    validate_object_type, validate_privilege_type, validate_syslog_access,
)
from redshift.user import RedshiftUser
from tests.fakes import FakeRedshift


def mk_user(user_id=1000, user_name='alice', **kw):
    return RedshiftUser(user_name=user_name, user_id=user_id,
                        super_user=False, **kw)


# ---------------- CSRF / session helpers ----------------

def test_csrf_token_roundtrip_and_rejection():
    session = {}
    init_session(session)
    token = get_csrf_token(session)
    assert validate_csrf_token(session, token)
    assert not validate_csrf_token(session, 'wrong')
    assert not validate_csrf_token(session, '')
    assert not validate_csrf_token(session, None)
    assert not validate_csrf_token({}, token)


def test_session_expiry_inactivity_window(monkeypatch):
    monkeypatch.setenv('RSMATE_SESSION_TIMEOUT_SECONDS', '60')
    session = {}
    init_session(session)
    now = session['_session_last_seen_at']
    assert check_session_expiry(session, now=now + 59)
    assert not check_session_expiry(session, now=now + 61)
    # Activity slides the window
    touch_session(session, now=now + 50)
    assert check_session_expiry(session, now=now + 100)
    assert not check_session_expiry({}, now=now)  # never initialized


def test_session_expiry_disabled_with_zero(monkeypatch):
    monkeypatch.setenv('RSMATE_SESSION_TIMEOUT_SECONDS', '0')
    assert check_session_expiry({'_session_last_seen_at': 0})


# ---------------- CSRF / expiry enforced by the real app ----------------

@pytest.fixture(scope='module')
def client():
    import app as appmod
    return TestClient(appmod.app, raise_server_exceptions=False)


def page_token(client):
    r = client.get('/')
    assert r.status_code == 200
    m = re.search(r'name="csrf-token" content="([^"]+)"', r.text)
    assert m, 'csrf meta tag missing from page'
    return m.group(1)


def test_connect_page_has_csrf_token_and_ssl_select(client):
    r = client.get('/')
    assert 'name="csrf-token"' in r.text
    assert 'sslmode' in r.text and 'verify-ca' in r.text


def test_forged_post_rejected_before_handler(client):
    page_token(client)
    r = client.post('/role/create', data={'role_name': 'evil'},
                    follow_redirects=False)
    assert r.status_code == 403


def test_wrong_token_post_rejected(client):
    page_token(client)
    r = client.post('/role/create',
                    data={'role_name': 'evil', '_csrf_token': 'forged'},
                    follow_redirects=False)
    assert r.status_code == 403


def test_forged_delete_rejected(client):
    page_token(client)
    assert client.delete('/user/1000').status_code == 403
    assert client.delete('/role/somerole').status_code == 403
    assert client.delete('/group/somegroup').status_code == 403


def test_valid_token_passes_csrf(client):
    token = page_token(client)
    # Missing connection fields -> handler runs and redirects back to /
    # (303), proving CSRF passed; a forged request would 403 instead.
    r = client.post('/', data={'_csrf_token': token},
                    follow_redirects=False)
    assert r.status_code == 303
    # Header form (what htmx sends) also passes; token rotated by the
    # previous connect attempt, so fetch a fresh one first.
    token = page_token(client)
    r = client.post('/', data={}, headers={'X-CSRF-Token': token},
                    follow_redirects=False)
    assert r.status_code == 303


def test_expired_session_redirected_to_connect(client, monkeypatch):
    page_token(client)
    monkeypatch.setenv('RSMATE_SESSION_TIMEOUT_SECONDS', '1')
    time.sleep(1.1)
    r = client.get('/users', follow_redirects=False)
    assert r.status_code == 303
    assert r.headers['location'] == '/'


def test_expired_htmx_request_gets_hx_redirect(client, monkeypatch):
    token = page_token(client)
    monkeypatch.setenv('RSMATE_SESSION_TIMEOUT_SECONDS', '1')
    time.sleep(1.1)
    r = client.post('/user/save-groups', data={},
                    headers={'X-CSRF-Token': token, 'HX-Request': 'true'},
                    follow_redirects=False)
    assert r.status_code == 401
    assert r.headers.get('hx-redirect') == '/'


# ---------------- DDL validation allowlists ----------------

def test_validate_int_rejects_injection():
    assert validate_int('5', 'connection_limit') == 5
    assert validate_int(5, 'connection_limit') == 5
    for bad in ['5; DROP USER alice', '5 OR 1=1', 1.5, True, None, '']:
        with pytest.raises(ValueError):
            validate_int(bad, 'connection_limit')


def test_keyword_allowlists():
    assert validate_privilege_type('select') == 'SELECT'
    assert validate_object_type('table') == 'TABLE'
    assert validate_syslog_access('restricted') == 'RESTRICTED'
    for fn, bad in [(validate_privilege_type, 'SELECT; DROP'),
                    (validate_privilege_type, 'SUPERUSER'),
                    (validate_object_type, 'DATABASE'),
                    (validate_syslog_access, 'UNRESTRICTED; DROP')]:
        with pytest.raises(ValueError):
            fn(bad)
    with pytest.raises(ValueError):
        validate_choice('x', {'A'}, 'field')


def test_create_user_numeric_injection_blocked():
    rs = FakeRedshift()
    u = mk_user(connection_limit='1; DROP USER alice', password='pw12345')
    assert RedshiftUser.create_user(u, rs) is None
    assert rs.commands == []


def test_create_user_syslog_injection_blocked():
    rs = FakeRedshift()
    u = mk_user(syslog_access='UNRESTRICTED; DROP USER alice',
                password='pw12345')
    assert RedshiftUser.create_user(u, rs) is None
    assert rs.commands == []


def test_grant_privilege_keyword_injection_blocked():
    rs = FakeRedshift()
    u = mk_user()
    assert not u.grant_privilege('public', 't', 'TABLE',
                                 'SELECT; DROP USER alice', rs)
    assert not u.grant_privilege('public', 't', 'TABLE; DROP', 'SELECT', rs)
    assert not u.revoke_privilege('public', 't', 'DATABASE', 'SELECT', rs)
    assert rs.commands == []


def test_role_grant_privilege_keyword_injection_blocked():
    rs = FakeRedshift()
    role = RedshiftRole(role_name='analyst')
    assert not role.grant_privilege('public', 't', 'TABLE', 'GRANT', rs)
    assert rs.commands == []


# ---------------- Server-side system user/role guards ----------------

def test_is_system_user():
    assert is_system_user(1, 'whoever')
    assert is_system_user(100, 'whoever')
    assert is_system_user(9999, 'rdsdb')
    assert is_system_user(None, 'awsuser')
    assert not is_system_user(101, 'alice')
    assert is_system_role('sys:monitor')
    assert not is_system_role('analyst')


@pytest.mark.parametrize('user', [mk_user(user_id=1, user_name='rooty'),
                                  mk_user(user_id=100, user_name='edge'),
                                  mk_user(user_id=5000, user_name='rdsdb')])
def test_system_user_delete_rejected_server_side(user):
    rs = FakeRedshift()
    assert user.delete(rs) is False
    assert rs.commands == []


def test_system_user_update_and_membership_rejected():
    rs = FakeRedshift(responses={'pg_user_info': [(1, 'rdsdb', True, False,
                                                   False, None, None, None)]})
    u = mk_user(user_id=1, user_name='rdsdb', groups=['g1'], roles=['r1'])
    assert u.update(rs) is False
    assert u.save_groups(rs) is False
    assert u.save_roles(rs) is False
    assert u.grant_privilege('public', 't', 'TABLE', 'SELECT', rs) is False
    assert u.revoke_privilege('public', 't', 'TABLE', 'SELECT', rs) is False
    assert rs.commands == []


def test_create_reserved_system_user_rejected():
    rs = FakeRedshift()
    u = mk_user(user_name='rdsdb', password='pw12345')
    assert RedshiftUser.create_user(u, rs) is None
    assert rs.commands == []


def test_normal_user_delete_still_works():
    rs = FakeRedshift()
    assert mk_user().delete(rs) is True
    assert rs.commands == ['DROP USER alice;']


def test_system_role_ops_rejected():
    rs = FakeRedshift()
    role = RedshiftRole(role_name='sys:monitor')
    assert role.delete(rs) is False
    assert role.grant_privilege('public', 't', 'TABLE', 'SELECT', rs) is False
    assert RedshiftRole.create_role('sys:evil', rs) is None
    analyst = RedshiftRole(role_name='analyst')
    assert analyst.add_nested_role('sys:monitor', rs) is False
    assert rs.commands == []


def test_group_membership_system_user_rejected():
    rs = FakeRedshift()
    group = RedshiftGroup(group_name='wlm_group')
    assert group.add_user('rdsdb', rs) is False
    assert group.remove_user('awsuser', rs) is False
    assert rs.commands == []
    assert group.add_user('alice', rs) is True


# ---------------- SSL option ----------------

def test_ssl_defaults_to_verify_ca():
    kwargs = Redshift(host='h').connect_kwargs()
    assert kwargs['ssl'] is True
    assert kwargs['sslmode'] == 'verify-ca'


def test_ssl_verify_full_and_disable():
    assert Redshift(sslmode='verify-full').connect_kwargs()['sslmode'] \
        == 'verify-full'
    kwargs = Redshift(sslmode='disable').connect_kwargs()
    assert kwargs['ssl'] is False and 'sslmode' not in kwargs


def test_ssl_invalid_mode_falls_back_to_default():
    assert Redshift(sslmode='bogus').sslmode == 'verify-ca'


def test_ssl_env_default(monkeypatch):
    monkeypatch.setenv('RSMATE_SSLMODE', 'verify-full')
    assert Redshift().sslmode == 'verify-full'
    # Explicit choice beats env
    assert Redshift(sslmode='disable').sslmode == 'disable'
