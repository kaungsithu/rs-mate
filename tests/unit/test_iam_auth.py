"""IAM authentication tests. boto3 is faked end to end: no AWS calls,
no credentials, no spend. Covers provisioned (WithIAM + classic),
Serverless, assume-role, expiry/refresh, honest error paths, config
validation, pool integration, and password mode staying unchanged.
"""
import threading
from datetime import datetime, timedelta, timezone

import pytest

from redshift import database as dbmod
from redshift.database import Redshift
from redshift.iam_auth import (
    IAMAuthError, IAMConfig, IAMCredentialProvider,
)

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)


class FakeClient:
    def __init__(self, session, service):
        self.session = session
        self.service = service

    def get_cluster_credentials_with_iam(self, **kw):
        self.session.calls.append(('with_iam', kw))
        return {'DbUser': 'IAMR:rsmate', 'DbPassword': 'tmp-pw-1',
                'Expiration': NOW + timedelta(hours=1),
                'NextRefreshTime': NOW + timedelta(minutes=45)}

    def get_cluster_credentials(self, **kw):
        self.session.calls.append(('classic', kw))
        return {'DbUser': kw['DbUser'], 'DbPassword': 'tmp-pw-2',
                'Expiration': NOW + timedelta(hours=1)}

    def get_credentials(self, **kw):
        self.session.calls.append(('serverless', kw))
        return {'dbUser': 'IAMR:rsmate', 'dbPassword': 'tmp-pw-3',
                'expiration': NOW + timedelta(hours=1),
                'nextRefreshTime': NOW + timedelta(minutes=45)}

    def assume_role(self, **kw):
        self.session.calls.append(('assume_role', kw))
        return {'Credentials': {
            'AccessKeyId': 'AKIAFAKE', 'SecretAccessKey': 'fake',
            'SessionToken': 'fake-token',
            'Expiration': NOW + timedelta(hours=1)}}


class FakeSession:
    def __init__(self, region_name='ap-southeast-1', credentials=object(),
                 error=None):
        self.region_name = region_name
        self._credentials = credentials
        self.error = error
        self.calls = []

    def get_credentials(self):
        return self._credentials

    def client(self, service, region_name=None):
        if self.error:
            raise self.error
        return FakeClient(self, service)


def provider(config, session=None, clock=lambda: NOW, **kw):
    session = session or FakeSession()
    return IAMCredentialProvider(
        config, session_factory=lambda region: session,
        clock=clock, **kw), session


# ---------------- minting: provisioned ----------------

def test_provisioned_without_db_user_uses_with_iam():
    p, session = provider(IAMConfig(
        region='ap-southeast-1', cluster_id='prod', db_name='dev'))
    creds = p.credentials()
    assert creds.db_user == 'IAMR:rsmate'
    assert session.calls == [('with_iam', {
        'DbName': 'dev', 'ClusterIdentifier': 'prod',
        'DurationSeconds': 3600})]
    # Password never leaks via repr.
    assert 'tmp-pw-1' not in repr(creds)


def test_provisioned_with_db_user_uses_classic_and_auto_create():
    p, session = provider(IAMConfig(
        region='ap-southeast-1', cluster_id='prod', db_user='admin',
        auto_create_user=True, duration_seconds=1800))
    creds = p.credentials()
    assert creds.db_user == 'admin'
    assert session.calls == [('classic', {
        'DbUser': 'admin', 'DbName': 'dev',
        'ClusterIdentifier': 'prod', 'DurationSeconds': 1800,
        'AutoCreate': True})]


def test_serverless_uses_get_credentials():
    p, session = provider(IAMConfig(
        region='ap-southeast-1', workgroup_name='wg', db_name='dev'))
    creds = p.credentials()
    assert creds.db_user == 'IAMR:rsmate'
    assert session.calls == [('serverless', {
        'workgroupName': 'wg', 'dbName': 'dev',
        'durationSeconds': 3600})]


def test_assume_role_then_mint_with_assumed_session():
    base = FakeSession()
    assumed = FakeSession()
    seen = {}

    def assumed_factory(creds, region):
        seen.update(creds=creds, region=region)
        return assumed

    p, _ = provider(
        IAMConfig(region='ap-southeast-1', cluster_id='prod',
                  role_arn='arn:aws:iam::123456789012:role/rsmate'),
        session=base, assumed_session_factory=assumed_factory)
    p.credentials()
    assert base.calls[0][0] == 'assume_role'
    assert base.calls[0][1]['RoleSessionName'] == 'rsmate'
    assert seen['region'] == 'ap-southeast-1'
    assert assumed.calls[0][0] == 'with_iam'


# ---------------- caching / refresh ----------------

def test_credentials_cached_until_refresh_due():
    clock = {'now': NOW}
    p, session = provider(
        IAMConfig(region='ap-southeast-1', cluster_id='prod'),
        clock=lambda: clock['now'])
    first = p.credentials()
    clock['now'] = NOW + timedelta(minutes=30)
    assert p.credentials() is first
    assert len(session.calls) == 1
    # Past NextRefreshTime (45m): re-mint transparently.
    clock['now'] = NOW + timedelta(minutes=46)
    p.credentials()
    assert len(session.calls) == 2


def test_refresh_margin_before_expiry_without_next_refresh():
    clock = {'now': NOW}
    p, session = provider(
        IAMConfig(region='ap-southeast-1', cluster_id='prod',
                  db_user='admin'),
        clock=lambda: clock['now'])
    p.credentials()
    clock['now'] = NOW + timedelta(minutes=57)  # expiry 60m, margin 2m
    assert len(session.calls) == 1
    p.credentials()
    assert len(session.calls) == 1
    clock['now'] = NOW + timedelta(minutes=59)
    p.credentials()
    assert len(session.calls) == 2


def test_concurrent_minting_is_single_flight():
    p, session = provider(IAMConfig(
        region='ap-southeast-1', cluster_id='prod'))
    threads = [threading.Thread(target=p.credentials)
               for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(session.calls) == 1


# ---------------- honest error paths ----------------

def test_no_credentials_in_environment_fails_loudly():
    p, _ = provider(
        IAMConfig(region='ap-southeast-1', cluster_id='prod'),
        session=FakeSession(credentials=None))
    with pytest.raises(IAMAuthError, match='no AWS credentials'):
        p.credentials()


def test_no_region_fails_loudly():
    p, _ = provider(IAMConfig(cluster_id='prod'),
                    session=FakeSession(region_name=None))
    with pytest.raises(IAMAuthError, match='no AWS region'):
        p.credentials()


def test_access_denied_names_the_permission():
    class Denied(Exception):
        response = {'Error': {'Code': 'AccessDenied',
                              'Message': 'not allowed'}}

    p, _ = provider(
        IAMConfig(region='ap-southeast-1', cluster_id='prod'),
        session=FakeSession(error=Denied()))
    with pytest.raises(IAMAuthError, match='GetClusterCredentials'):
        p.credentials()


def test_missing_boto3_is_actionable(monkeypatch):
    import builtins
    real_import = builtins.__import__

    def no_boto3(name, *a, **kw):
        if name == 'boto3':
            raise ImportError('no boto3')
        return real_import(name, *a, **kw)

    monkeypatch.setattr(builtins, '__import__', no_boto3)
    p = IAMCredentialProvider(IAMConfig(
        region='ap-southeast-1', cluster_id='prod'))
    with pytest.raises(IAMAuthError, match='needs boto3'):
        p.credentials()


# ---------------- config validation ----------------

@pytest.mark.parametrize('config, fragment', [
    (IAMConfig(region='ap-southeast-1'), 'exactly one of'),
    (IAMConfig(cluster_id='a', workgroup_name='b'), 'exactly one of'),
    (IAMConfig(cluster_id='a', region='nowhere'), 'does not look'),
    (IAMConfig(cluster_id='a', role_arn='not-an-arn'), 'role ARN'),
    (IAMConfig(cluster_id='a', auto_create_user=True),
     'Auto-create needs'),
    (IAMConfig(workgroup_name='wg', db_user='x',
               auto_create_user=True), 'provisioned-only'),
    (IAMConfig(cluster_id='a', duration_seconds=60), 'duration'),
    (IAMConfig(cluster_id='a', duration_seconds=7200), 'duration'),
])
def test_config_validation(config, fragment):
    assert any(fragment in p for p in config.validate())
    with pytest.raises(IAMAuthError):
        IAMCredentialProvider(config)


# ---------------- Redshift integration ----------------

def iam_rs(**kw):
    base = dict(host='prod.abc.ap-southeast-1.redshift.amazonaws.com',
                name='dev', auth_mode='iam',
                aws_region='ap-southeast-1', cluster_id='prod')
    base.update(kw)
    return Redshift(**base)


def test_iam_mode_stores_no_password_and_forces_ssl():
    rs = iam_rs(pwd='secret', sslmode='disable')
    assert rs.pwd is None
    assert rs.sslmode == 'verify-ca'
    assert rs.validation_problems() == []
    session = {}
    rs.store_db_info(session)
    loaded = Redshift.load_db_info(session)
    assert loaded.is_iam and loaded.pwd is None
    assert loaded.cluster_id == 'prod'


def test_iam_validation_problems_are_plain():
    rs = Redshift(host='h', name='dev', auth_mode='iam')
    problems = rs.validation_problems()
    assert any('exactly one of' in p for p in problems)


def test_password_mode_unchanged():
    rs = Redshift(host='h', name='dev', user='alice', pwd='secret')
    assert rs.validation_problems() == []
    kwargs = rs.connect_kwargs()
    assert kwargs['user'] == 'alice'
    assert kwargs['password'] == 'secret'
    assert Redshift(host='h').validation_problems()


def test_old_session_without_iam_fields_still_loads():
    import json
    session = {'dbinfo': Redshift.get_fernet().encrypt(json.dumps({
        'host': 'h', 'port': 5439, 'name': 'dev', 'user': 'alice',
        'pwd': 'secret', 'sslmode': 'verify-ca'}).encode()).decode()}
    rs = Redshift.load_db_info(session)
    assert rs.auth_mode == 'password' and rs.user == 'alice'


def test_pool_mints_fresh_kwargs_per_connection(monkeypatch):
    """Expired cached credentials must not kill new connections."""
    clock = {'now': NOW}
    session = FakeSession()
    fake_provider = IAMCredentialProvider(
        iam_rs().iam_config(),
        session_factory=lambda region: session,
        clock=lambda: clock['now'])
    monkeypatch.setattr(dbmod, '_iam_provider_for',
                        lambda rs: fake_provider)

    opened = []

    class FakeConn:
        def rollback(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(
        dbmod.redshift_connector, 'connect',
        lambda **kw: opened.append(kw) or FakeConn())

    rs = iam_rs()
    pool = dbmod._ConnectionPool(rs.connect_kwargs, max_size=2)
    conn = pool.checkout()
    pool.checkin(conn, healthy=False)  # discard; next checkout is new
    clock['now'] = NOW + timedelta(minutes=50)  # past refresh time
    pool.checkout()
    assert len(opened) == 2
    assert len(session.calls) == 2  # re-minted for the 2nd connection
    assert all(kw['user'] == 'IAMR:rsmate' for kw in opened)
    assert all(kw['ssl'] is True for kw in opened)


def test_identity_label_shows_db_user_and_expiry(monkeypatch):
    rs = iam_rs()
    session = FakeSession()
    fake_provider = IAMCredentialProvider(
        rs.iam_config(), session_factory=lambda region: session,
        clock=lambda: NOW)
    monkeypatch.setitem(dbmod._iam_providers, rs.identity_key(),
                        fake_provider)
    assert rs.identity_label() == 'IAM'
    fake_provider.credentials()
    label = rs.identity_label()
    assert 'IAMR:rsmate' in label and '13:00 UTC' in label
