"""In-process metadata cache with write invalidation (M6).

Catalog metadata (schema names, group/role name lists, one schema's
relations) changes rarely but was re-fetched on every page -- detail
pages fetched relations for *every* schema. Entries live for
RSMATE_METADATA_TTL seconds (default 60) keyed by connection identity,
and any successful DDL/DCL statement (Redshift.execute_cmd) drops the
whole cache for that connection, so the UI never shows stale metadata
after a write made through RSMate. External changes appear within TTL.
"""
import os
import threading
import time

_lock = threading.Lock()
_entries = {}  # (conn_key, kind, arg) -> (expires_at, value)


def _ttl():
    try:
        return max(0.0, float(os.getenv('RSMATE_METADATA_TTL', '60')))
    except ValueError:
        return 60.0


def conn_key(rs):
    return (getattr(rs, 'host', None), getattr(rs, 'port', None),
            getattr(rs, 'name', None), getattr(rs, 'user', None),
            getattr(rs, 'sslmode', None))


def get(rs, kind, arg, loader):
    """Return cached value or load, cache and return it (TTL-bound)."""
    ttl = _ttl()
    if ttl <= 0:
        return loader()
    key = (conn_key(rs), kind, arg)
    now = time.monotonic()
    with _lock:
        hit = _entries.get(key)
        if hit and hit[0] > now:
            return hit[1]
    value = loader()
    with _lock:
        _entries[key] = (now + ttl, value)
    return value


def invalidate(rs=None):
    """Drop cached metadata for one connection (or all if rs is None)."""
    with _lock:
        if rs is None:
            _entries.clear()
        else:
            ck = conn_key(rs)
            for key in [k for k in _entries if k[0] == ck]:
                del _entries[key]
