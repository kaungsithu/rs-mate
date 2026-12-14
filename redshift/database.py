from dataclasses import dataclass, asdict, field
from cryptography.fernet import Fernet
import logging
import redshift_connector
import hashlib
import json
import os
import queue
import threading
from typing import Optional
from .sql_queries import *
from redshift import cache as _metadata_cache

logger = logging.getLogger(__name__)


def record_error(rs, exc, context=None) -> str:
    """Record a failure on the connection object and log it.

    Model methods keep their bool/None return contract, but the reason
    is no longer print-and-swallowed: it lands on ``rs.last_error`` so
    the UI can toast the actual Redshift/validation message, and in
    the server log with context. Returns the message.
    """
    msg = str(exc) or exc.__class__.__name__
    if context:
        msg = f"{context}: {msg}"
    try:
        rs.last_error = msg
    except Exception:
        pass
    logger.error("%s", msg)
    return msg

redshift_connector.paramstyle = 'pyformat'


class _ConnectionPool:
    """Small thread-safe pool of redshift_connector connections.

    Historically every query opened a brand-new connection (TLS + auth
    handshake each time), which made pages with many catalog queries --
    and clusters with many users/tables -- painfully slow. Connections
    are now reused: checkout, run one statement, check back in. A
    connection that errors is discarded rather than returned to the pool.
    """

    def __init__(self, connect_kwargs: dict, max_size: int):
        self._connect_kwargs = connect_kwargs
        self._max_size = max(1, max_size)
        self._idle: "queue.Queue" = queue.Queue()
        self._lock = threading.Lock()
        self._created = 0          # live connections (idle + checked out)
        self.connections_opened = 0  # cumulative, for perf tests/metrics

    def _new_connection(self):
        conn = redshift_connector.connect(**self._connect_kwargs)
        with self._lock:
            self._created += 1
            self.connections_opened += 1
        return conn

    def checkout(self, timeout: float = 30.0):
        try:
            return self._idle.get_nowait()
        except queue.Empty:
            pass
        with self._lock:
            can_create = self._created < self._max_size
        if can_create:
            return self._new_connection()
        # Pool exhausted: wait for another request to check one back in.
        return self._idle.get(timeout=timeout)

    def checkin(self, conn, healthy: bool = True):
        if healthy:
            try:
                conn.rollback()  # end any open read transaction
            except Exception:
                healthy = False
        if healthy:
            self._idle.put(conn)
        else:
            with self._lock:
                self._created -= 1
            try:
                conn.close()
            except Exception:
                pass

    def close_all(self):
        while True:
            try:
                conn = self._idle.get_nowait()
            except queue.Empty:
                return
            with self._lock:
                self._created -= 1
            try:
                conn.close()
            except Exception:
                pass


# Pools are class-level, keyed by connection identity, because Redshift
# instances are rebuilt per request from the (encrypted) session.
_pools: dict = {}
_pools_lock = threading.Lock()


def _pool_for(rs: "Redshift") -> _ConnectionPool:
    pwd_fingerprint = hashlib.sha256((rs.pwd or '').encode()).hexdigest()
    key = (rs.host, rs.port, rs.name, rs.user, pwd_fingerprint, rs.sslmode)
    with _pools_lock:
        pool = _pools.get(key)
        if pool is None:
            max_size = int(os.getenv('RSMATE_POOL_SIZE', '5'))
            pool = _ConnectionPool(rs.connect_kwargs(), max_size=max_size)
            _pools[key] = pool
        return pool


def close_all_pools():
    """Close every pooled connection (shutdown/tests)."""
    with _pools_lock:
        pools = list(_pools.values())
        _pools.clear()
    for pool in pools:
        pool.close_all()


# SSL modes offered in the connect form. The driver defaults to
# ssl=True/sslmode='verify-ca'; we make it explicit and configurable
# instead of relying on the implicit default. 'disable' turns SSL off
# entirely and exists only for local emulators/dev clusters.
SSLMODES = ('verify-ca', 'verify-full', 'disable')
DEFAULT_SSLMODE = 'verify-ca'


def default_sslmode() -> str:
    env = os.getenv('RSMATE_SSLMODE', '').strip().lower()
    return env if env in SSLMODES else DEFAULT_SSLMODE


@dataclass
class Redshift:
    host: Optional[str] = None
    port: Optional[int] = 5439
    name: str = 'dev'
    user: Optional[str] = None
    pwd: Optional[str] = None
    sslmode: Optional[str] = None  # None -> env/default in __post_init__
    # Last failure message for UI surfacing; never persisted to session.
    last_error: Optional[str] = field(default=None, repr=False)

    def __post_init__(self):
        mode = (self.sslmode or '').strip().lower()
        self.sslmode = mode if mode in SSLMODES else default_sslmode()

    def connect_kwargs(self) -> dict:
        """Kwargs for redshift_connector.connect, SSL explicit."""
        kwargs = dict(host=self.host, port=self.port, database=self.name,
                      user=self.user, password=self.pwd)
        if self.sslmode == 'disable':
            kwargs['ssl'] = False
        else:
            kwargs['ssl'] = True
            kwargs['sslmode'] = self.sslmode
        return kwargs
    # _password: bytes = field(default=b'', repr=False)

    # @property
    # def password(self) -> bytes:
    #     return Redshift.get_fernet().decrypt(self._password).decode()
    
    # @password.setter
    # def password(self, val: str) -> None:
    #     self._password = Redshift.get_fernet().encrypt(val.encode())

    # def __post_init__(self):
    #     if self.pwd:
    #         self.password = self.pwd
    #         self.pwd = None


    @staticmethod
    def get_fernet() -> Fernet:
        env_key = 'RSMATE_FERNET_KEY'
        # Get Fernet object with key from env var; create one if none is set.
        # Accepts a standard Fernet key (urlsafe-base64, as generated by
        # Fernet.generate_key() and documented in .env.example) and, for
        # backwards compatibility, a hex-encoded key.
        raw = os.environ.get(env_key, '').strip()
        if raw:
            try:
                return Fernet(raw.encode())
            except (ValueError, TypeError):
                return Fernet(bytes.fromhex(raw))
        key = Fernet.generate_key()
        os.environ[env_key] = key.decode()
        return Fernet(key)

    def store_db_info(self, session):
        data = asdict(self)
        data.pop('last_error', None)
        session['dbinfo'] = Redshift.get_fernet().encrypt(json.dumps(data).encode()).decode()

    @staticmethod
    def load_db_info(session):
        try:
            return Redshift(**json.loads(Redshift.get_fernet().decrypt(session.get('dbinfo').encode()).decode()))
        except Exception as e:
            logger.error("Could not load connection info from session: %s", e)
            return None

    def run_sql(self, query: str, args=None, fetch=True) -> list | int | None:
        pool = _pool_for(self)
        conn = None
        try:
            conn = pool.checkout()
            with conn.cursor() as cursor:
                cursor.execute(query, args=args)
                if fetch:
                    results = cursor.fetchall()
                else:
                    conn.commit()
                    results = cursor.rowcount
            pool.checkin(conn, healthy=True)
            return results
        except Exception as e:
            if conn is not None:
                pool.checkin(conn, healthy=False)
            record_error(self, e, 'Database error')
            return None

    def execute_query(self, query: str, args=None) -> list | None:
        self.last_error = None
        try:
            return self.run_sql(query, args, fetch=True)
        except Exception as e:
            record_error(self, e)
            return None

    def execute_cmd(self, query: str, args=None) -> bool:
        self.last_error = None
        if not query or not query.strip():
            # No-op statement (e.g. ALTER with no changes): success,
            # and never send an empty string to the cluster.
            return True
        try:
            ok = self.run_sql(query, args, fetch=False) == -1
            if ok:
                # Any successful DDL/DCL invalidates cached catalog
                # metadata for this connection (M6 cache).
                _metadata_cache.invalidate(self)
            return ok
        except Exception as e:
            record_error(self, e)
            return False

    def test_conn(self) -> bool:
        'Test connection by selecting 1. Returns True if successful.'
        return self.execute_query('SELECT 1') is not None
    
    def get_all_schemas(self) -> list:
        results = self.execute_query(GET_ALL_SCHEMAS, (self.name,))
        return [row[0] for row in results] if results else []
    
    def get_schema_tables(self, schema: str) -> list:
        results = self.execute_query(GET_SCHEMA_TABLES, (self.name, schema,))
        return [row[0] for row in results] if results else []
    
    def get_schema_views(self, schema: str) -> list:
        results = self.execute_query(GET_SCHEMA_VIEWS, (self.name, schema,))
        return [row[0] for row in results] if results else []
    
    def get_schema_functions(self, schema: str) -> list:
        results = self.execute_query(GET_SCHEMA_FUNCTIONS, (self.name, schema,))
        return [row[0] for row in results] if results else []
    
    def get_schema_procedures(self, schema: str) -> list:
        results = self.execute_query(GET_SCHEMA_PROCEDURES, (self.name, schema,))
        return [row[0] for row in results] if results else []
        
    def determine_object_type(self, schema_name: str, object_name: str, privilege_type: str, schema_relations: dict) -> str:
        """
        Determine the type of database object based on schema relations and privilege type
        
        Args:
            schema_name: The name of the schema
            object_name: The name of the object
            privilege_type: The type of privilege (SELECT, INSERT, UPDATE, DELETE, EXECUTE)
            schema_relations: Dictionary of schema relations from session
            
        Returns:
            str: The object type (TABLE, VIEW, FUNCTION, PROCEDURE, SCHEMA)
        """
        # Check if we have schema relations for this schema
        if schema_name in schema_relations:
            schema_data = schema_relations[schema_name]
            
            # For EXECUTE privilege, check if it's a function or procedure
            if privilege_type == 'EXECUTE':
                if object_name in schema_data.get('functions', []):
                    return 'FUNCTION'
                elif object_name in schema_data.get('procedures', []):
                    return 'PROCEDURE'
                else:
                    # If not found in cached data, query the database directly
                    functions = self.get_schema_functions(schema_name)
                    if object_name in functions:
                        return 'FUNCTION'
                    
                    procedures = self.get_schema_procedures(schema_name)
                    if object_name in procedures:
                        return 'PROCEDURE'
                    
                    # Default to FUNCTION if we can't determine
                    return 'FUNCTION'
            
            # For other privileges, check if it's a table or view
            else:
                if object_name in schema_data.get('tables', []):
                    return 'TABLE'
                elif object_name in schema_data.get('views', []):
                    return 'VIEW'
                else:
                    # If not found in cached data, query the database directly
                    tables = self.get_schema_tables(schema_name)
                    if object_name in tables:
                        return 'TABLE'
                    
                    views = self.get_schema_views(schema_name)
                    if object_name in views:
                        return 'VIEW'
                    
                    # If object name is empty or special value, it might be a schema-level privilege
                    if not object_name or object_name == schema_name:
                        return 'SCHEMA'
                    
                    # Default to TABLE if we can't determine
                    # This is a reasonable default since tables are more common than views
                    return 'TABLE'
        else:
            # If we don't have schema relations, query the database directly
            if privilege_type == 'EXECUTE':
                functions = self.get_schema_functions(schema_name)
                if object_name in functions:
                    return 'FUNCTION'
                
                procedures = self.get_schema_procedures(schema_name)
                if object_name in procedures:
                    return 'PROCEDURE'
                
                return 'FUNCTION'  # Default
            else:
                tables = self.get_schema_tables(schema_name)
                if object_name in tables:
                    return 'TABLE'
                
                views = self.get_schema_views(schema_name)
                if object_name in views:
                    return 'VIEW'
                
                # If object name is empty or special value, it might be a schema-level privilege
                if not object_name or object_name == schema_name:
                    return 'SCHEMA'
                
                return 'TABLE'  # Default
