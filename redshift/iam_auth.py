"""IAM authentication for Redshift connections.

RSMate can connect with temporary database credentials minted from
the AWS identity of the environment it runs in, instead of a stored
database password. Two Redshift flavours are supported:

- Provisioned clusters, via the ``redshift`` API. When no explicit
  DbUser is configured we prefer ``GetClusterCredentialsWithIAM``:
  the database user is derived from the IAM identity
  (``IAM:<user>`` / ``IAMR:<role>``), so there is no user name to
  guess or keep in sync, and group membership follows the IAM role.
  When the operator names a DbUser (or asks us to auto-create it),
  the classic ``GetClusterCredentials`` is used, because only it
  accepts ``DbUser``/``AutoCreate``/``DbGroups``.
- Serverless workgroups, via ``redshift-serverless``
  ``GetCredentials`` (identity-derived user, like WithIAM).

Credentials are short-lived (15-60 minutes), so they are cached
until shortly before expiry and re-minted transparently; the
connection pool asks this module for fresh kwargs whenever it opens
a new physical connection, so a long-lived session never dies just
because the first minted password expired. Existing pooled
connections are unaffected by credential expiry -- Redshift only
checks the password at connect time.

Security rules:
- Temporary passwords are never logged and never stored in the
  session; only the (non-secret) IAM configuration is.
- If IAM mode is selected but the environment cannot provide AWS
  credentials, we fail loudly with an actionable message. We never
  silently fall back to password auth.
"""

import logging
import os
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

logger = logging.getLogger(__name__)

AUTH_MODES = ('password', 'iam')
DEFAULT_DURATION_SECONDS = 3600
MIN_DURATION_SECONDS = 900    # AWS floor for temporary credentials
MAX_DURATION_SECONDS = 3600   # AWS ceiling
# Re-mint this long before the stated expiry (or at NextRefreshTime,
# whichever comes first) so a slow connect never races expiry.
REFRESH_MARGIN = timedelta(seconds=120)

_REGION_RE = re.compile(r'^[a-z]{2}(-[a-z]+)+-\d+$')
_ROLE_ARN_RE = re.compile(r'^arn:aws[a-z-]*:iam::\d{12}:role/.+$')


class IAMAuthError(Exception):
    """IAM auth cannot proceed; message is safe to show the operator."""


@dataclass(frozen=True)
class IAMConfig:
    """Non-secret IAM connection settings (safe to store in session)."""
    region: Optional[str] = None
    cluster_id: Optional[str] = None      # provisioned
    workgroup_name: Optional[str] = None  # serverless
    role_arn: Optional[str] = None        # optional role to assume
    db_user: Optional[str] = None         # optional explicit DbUser
    auto_create_user: bool = False
    duration_seconds: int = DEFAULT_DURATION_SECONDS
    db_name: str = 'dev'

    def validate(self) -> list:
        """Return a list of human-readable configuration problems."""
        problems = []
        if bool(self.cluster_id) == bool(self.workgroup_name):
            problems.append(
                'IAM mode needs exactly one of Cluster identifier '
                '(provisioned) or Workgroup name (Serverless).')
        if self.region and not _REGION_RE.match(self.region.strip()):
            problems.append(
                f'"{self.region}" does not look like an AWS region '
                '(e.g. ap-southeast-1).')
        if self.role_arn and not _ROLE_ARN_RE.match(self.role_arn.strip()):
            problems.append(
                'IAM role to assume must be a role ARN '
                '(arn:aws:iam::<account>:role/<name>).')
        if self.auto_create_user and not self.db_user:
            problems.append(
                'Auto-create needs an explicit DbUser; without one '
                'the user is derived from the IAM identity.')
        if self.auto_create_user and self.workgroup_name:
            problems.append(
                'Auto-create is provisioned-only; Serverless derives '
                'the user from the IAM identity.')
        if not (MIN_DURATION_SECONDS <= int(self.duration_seconds or 0)
                <= MAX_DURATION_SECONDS):
            problems.append(
                f'Credential duration must be '
                f'{MIN_DURATION_SECONDS}-{MAX_DURATION_SECONDS} seconds.')
        return problems

    @property
    def is_serverless(self) -> bool:
        return bool(self.workgroup_name)


@dataclass(frozen=True)
class TemporaryCredentials:
    db_user: str
    db_password: str  # never log this
    expiration: datetime
    next_refresh: Optional[datetime] = None

    def __repr__(self):  # keep the password out of logs/tracebacks
        return (f'TemporaryCredentials(db_user={self.db_user!r}, '
                f'expiration={self.expiration.isoformat()})')

    def refresh_due(self, now: datetime) -> bool:
        if self.next_refresh and now >= self.next_refresh:
            return True
        return now >= self.expiration - REFRESH_MARGIN


def _default_session_factory(region):
    """Build a boto3 session from the default credential chain.

    Imported lazily so password-only deployments never need boto3
    importable at startup, and so tests can inject fakes.
    """
    try:
        import boto3
    except ImportError as exc:
        raise IAMAuthError(
            'IAM mode needs boto3, which is not installed. '
            'Install requirements.txt, or switch back to password '
            'authentication.') from exc
    return boto3.session.Session(region_name=region or None)


def _explain_aws_error(exc: Exception, config: IAMConfig) -> IAMAuthError:
    """Translate boto3/botocore failures into operator guidance."""
    name = exc.__class__.__name__
    if name in ('NoCredentialsError', 'PartialCredentialsError',
                'CredentialRetrievalError'):
        return IAMAuthError(
            'IAM mode selected, but no AWS credentials were found in '
            'this environment. Give RSMate an identity first: an '
            'instance/task role, AWS_ACCESS_KEY_ID/'
            'AWS_SECRET_ACCESS_KEY, an AWS profile (AWS_PROFILE, '
            'including SSO via `aws sso login`), or run it where '
            'such credentials exist. RSMate will not fall back to '
            'password authentication on its own.')
    if name == 'NoRegionError':
        return IAMAuthError(
            'IAM mode selected, but no AWS region is configured. '
            'Set the Region field on the connect form (or '
            'AWS_DEFAULT_REGION) to the region of the cluster/'
            'workgroup.')
    response = getattr(exc, 'response', None) or {}
    error = response.get('Error') or {}
    code = error.get('Code') or name
    message = error.get('Message') or str(exc)
    if code in ('AccessDenied', 'AccessDeniedException',
                'UnauthorizedOperation', 'AuthFailure'):
        target = config.workgroup_name or config.cluster_id
        return IAMAuthError(
            f'AWS denied the IAM credential request for {target} '
            f'({code}: {message}). Check the identity RSMate runs '
            'as has redshift:GetClusterCredentials / '
            'redshift:GetClusterCredentialsWithIAM (provisioned) or '
            'redshift-serverless:GetCredentials (Serverless) on '
            'this cluster/workgroup and database user -- see the '
            'README IAM section for a scoped policy example.')
    if code in ('ClusterNotFound', 'WorkgroupNotFoundException',
                'ResourceNotFoundException'):
        return IAMAuthError(
            f'AWS could not find the cluster/workgroup in region '
            f'{config.region or "(default)"} ({code}: {message}). '
            'Check the identifier and region match.')
    return IAMAuthError(
        f'IAM credential request failed ({code}: {message}).')


class IAMCredentialProvider:
    """Thread-safe cache of temporary Redshift credentials.

    One provider per connection identity (the pool owns it). Minting
    happens under a lock so concurrent checkouts share one AWS call.
    """

    def __init__(self, config: IAMConfig,
                 session_factory: Optional[Callable] = None,
                 clock: Optional[Callable[[], datetime]] = None,
                 assumed_session_factory: Optional[Callable] = None):
        problems = config.validate()
        if problems:
            raise IAMAuthError(' '.join(problems))
        self.config = config
        self._session_factory = session_factory or _default_session_factory
        self._assumed_session_factory = assumed_session_factory
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._lock = threading.Lock()
        self._cached: Optional[TemporaryCredentials] = None

    # -- public -----------------------------------------------------
    def credentials(self) -> TemporaryCredentials:
        now = self._clock()
        with self._lock:
            if self._cached and not self._cached.refresh_due(now):
                return self._cached
            creds = self._mint()
            self._cached = creds
            logger.info(
                'Minted temporary Redshift credentials for DbUser %s '
                '(expires %s)', creds.db_user,
                creds.expiration.isoformat())
            return creds

    @property
    def cached(self) -> Optional[TemporaryCredentials]:
        """Last minted credentials, without triggering a mint."""
        return self._cached

    # -- minting ----------------------------------------------------
    def _session(self):
        session = self._session_factory(self.config.region)
        # Fail early and clearly when the chain finds nothing, rather
        # than surfacing a raw botocore traceback from the API call.
        get_creds = getattr(session, 'get_credentials', None)
        if callable(get_creds) and get_creds() is None:
            raise _explain_aws_error(
                type('NoCredentialsError', (Exception,), {})(),
                self.config)
        region = self.config.region or getattr(session, 'region_name', None)
        if not region:
            raise _explain_aws_error(
                type('NoRegionError', (Exception,), {})(), self.config)
        if self.config.role_arn:
            session = self._assume_role(session, region)
        return session, region

    def _assume_role(self, session, region):
        sts = session.client('sts', region_name=region)
        try:
            resp = sts.assume_role(
                RoleArn=self.config.role_arn,
                RoleSessionName='rsmate',
                DurationSeconds=int(self.config.duration_seconds))
        except Exception as exc:
            raise _explain_aws_error(exc, self.config) from exc
        c = resp['Credentials']
        if self._assumed_session_factory is not None:
            return self._assumed_session_factory(c, region)
        import boto3
        return boto3.session.Session(
            aws_access_key_id=c['AccessKeyId'],
            aws_secret_access_key=c['SecretAccessKey'],
            aws_session_token=c['SessionToken'],
            region_name=region)

    def _mint(self) -> TemporaryCredentials:
        session, region = self._session()
        cfg = self.config
        try:
            if cfg.is_serverless:
                client = session.client('redshift-serverless',
                                        region_name=region)
                resp = client.get_credentials(
                    workgroupName=cfg.workgroup_name,
                    dbName=cfg.db_name,
                    durationSeconds=int(cfg.duration_seconds))
                return TemporaryCredentials(
                    db_user=resp['dbUser'],
                    db_password=resp['dbPassword'],
                    expiration=resp['expiration'],
                    next_refresh=resp.get('nextRefreshTime'))
            client = session.client('redshift', region_name=region)
            if cfg.db_user:
                resp = client.get_cluster_credentials(
                    DbUser=cfg.db_user,
                    DbName=cfg.db_name,
                    ClusterIdentifier=cfg.cluster_id,
                    DurationSeconds=int(cfg.duration_seconds),
                    AutoCreate=bool(cfg.auto_create_user))
                return TemporaryCredentials(
                    db_user=resp['DbUser'],
                    db_password=resp['DbPassword'],
                    expiration=resp['Expiration'])
            resp = client.get_cluster_credentials_with_iam(
                DbName=cfg.db_name,
                ClusterIdentifier=cfg.cluster_id,
                DurationSeconds=int(cfg.duration_seconds))
            return TemporaryCredentials(
                db_user=resp['DbUser'],
                db_password=resp['DbPassword'],
                expiration=resp['Expiration'],
                next_refresh=resp.get('NextRefreshTime'))
        except IAMAuthError:
            raise
        except Exception as exc:
            raise _explain_aws_error(exc, cfg) from exc


def env_default_region() -> Optional[str]:
    return (os.getenv('AWS_REGION') or os.getenv('AWS_DEFAULT_REGION')
            or None)
