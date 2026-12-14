"""Fast catalog access for large clusters (M6).

Before: list pages fetched every user/role/group, rendered every row
(with a delete modal each), then fired one htmx query per row per
badge column -- 4,001 queries for 2,000 users. Detail pages fetched
tables/views/functions/procedures for every schema (4 x schemas) and
stored them all in the session cookie.

Now: server-side pagination + search (LIMIT/OFFSET + COUNT), badge
data for the visible page in one batched query per column, schema
relations for one schema in one query (lazy tab), and name lists /
relations behind a TTL metadata cache invalidated on any write.
"""
from dataclasses import dataclass, field
import math

from redshift import cache, sql_queries as sql

DEFAULT_PER_PAGE = 50
MAX_PER_PAGE = 100
RELATIONS_LIMIT = 300  # per schema tab; picker searches beyond this


def like_pattern(search: str) -> str:
    """Escaped ILIKE contains-pattern for a user search string."""
    s = (search or '').strip()
    s = s.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
    return f'%{s}%'


def clamp_page(page, per_page):
    try:
        page = max(1, int(page))
    except (TypeError, ValueError):
        page = 1
    try:
        per_page = min(MAX_PER_PAGE, max(10, int(per_page)))
    except (TypeError, ValueError):
        per_page = DEFAULT_PER_PAGE
    return page, per_page


@dataclass
class Page:
    items: list = field(default_factory=list)
    total: int = 0
    page: int = 1
    per_page: int = DEFAULT_PER_PAGE
    search: str = ''

    @property
    def pages(self):
        return max(1, math.ceil(self.total / self.per_page))

    @property
    def has_prev(self):
        return self.page > 1

    @property
    def has_next(self):
        return self.page < self.pages

    @property
    def range_text(self):
        if not self.total:
            return '0 results'
        lo = (self.page - 1) * self.per_page + 1
        hi = min(self.total, lo + len(self.items) - 1)
        return f'{lo}–{hi} of {self.total:,}'


def _count(rs, query, args):
    rows = rs.execute_query(query, args)
    return int(rows[0][0]) if rows else 0


def _badges(rs, template, keys):
    """One batched query -> {key: [values]} for the page's keys."""
    out = {k: [] for k in keys}
    if not keys:
        return out
    query = template.format(placeholders=','.join(['%s'] * len(keys)))
    for key, value in (rs.execute_query(query, tuple(keys)) or []):
        out.setdefault(key, []).append(value)
    return out


def users_page(rs, search='', page=1, per_page=DEFAULT_PER_PAGE) -> Page:
    from redshift.user import RedshiftUser
    page, per_page = clamp_page(page, per_page)
    pat = like_pattern(search)
    total = _count(rs, sql.COUNT_USERS, (pat,))
    rows = rs.execute_query(
        sql.GET_USERS_PAGE, (pat, per_page, (page - 1) * per_page)) or []
    cols = ['user_id', 'user_name', 'super_user', 'can_create_db',
            'can_update_catalog', 'password_expiry', 'session_defaults',
            'connection_limit']
    users = RedshiftUser.map_results(rows, cols)
    ids = [u.user_id for u in users]
    groups = _badges(rs, sql.GET_USER_GROUPS_BATCH, ids)
    roles = _badges(rs, sql.GET_USER_ROLES_BATCH, ids)
    for u in users:
        u.groups = groups.get(u.user_id, [])
        u.roles = roles.get(u.user_id, [])
    return Page(users, total, page, per_page, search or '')


def roles_page(rs, search='', page=1, per_page=DEFAULT_PER_PAGE) -> Page:
    from redshift.role import RedshiftRole
    page, per_page = clamp_page(page, per_page)
    pat = like_pattern(search)
    total = _count(rs, sql.COUNT_ROLES, (pat,))
    rows = rs.execute_query(
        sql.GET_ROLES_PAGE, (pat, per_page, (page - 1) * per_page)) or []
    roles = [RedshiftRole(role_name=r[1], role_id=r[0],
                          owner_name=r[2] if len(r) > 2 else None)
             for r in rows]
    names = [r.role_name for r in roles]
    users = _badges(rs, sql.GET_ROLE_USERS_BATCH, names)
    nested = _badges(rs, sql.GET_ROLE_NESTED_BATCH, names)
    for r in roles:
        r.users = set(users.get(r.role_name, []))
        r.nested_roles = set(nested.get(r.role_name, []))
    return Page(roles, total, page, per_page, search or '')


def groups_page(rs, search='', page=1, per_page=DEFAULT_PER_PAGE) -> Page:
    from redshift.group import RedshiftGroup
    page, per_page = clamp_page(page, per_page)
    pat = like_pattern(search)
    total = _count(rs, sql.COUNT_GROUPS, (pat,))
    rows = rs.execute_query(
        sql.GET_GROUPS_PAGE, (pat, per_page, (page - 1) * per_page)) or []
    groups = [RedshiftGroup(group_name=r[0]) for r in rows]
    users = _badges(rs, sql.GET_GROUP_USERS_BATCH,
                    [g.group_name for g in groups])
    for g in groups:
        g.users = set(users.get(g.group_name, []))
    return Page(groups, total, page, per_page, search or '')


def schemas_page(rs, search='', page=1, per_page=DEFAULT_PER_PAGE) -> Page:
    page, per_page = clamp_page(page, per_page)
    pat = like_pattern(search)
    total = _count(rs, sql.COUNT_SCHEMAS, (rs.name, pat))
    rows = rs.execute_query(
        sql.GET_SCHEMAS_PAGE,
        (rs.name, pat, per_page, (page - 1) * per_page)) or []
    return Page([r[0] for r in rows], total, page, per_page, search or '')


# ===== Cached metadata (invalidated on any write, see cache.py) =====

def schema_names(rs):
    return cache.get(rs, 'schemas', None, lambda: [
        r[0] for r in (rs.execute_query(sql.GET_ALL_SCHEMAS,
                                        (rs.name,)) or [])])


def group_names(rs):
    return cache.get(rs, 'groups', None, lambda: [
        r[0] for r in (rs.execute_query(sql.GET_ALL_GROUPS) or [])])


def role_names(rs):
    return cache.get(rs, 'roles', None, lambda: [
        r[1] for r in (rs.execute_query(sql.GET_ALL_ROLES) or [])])


def user_names(rs):
    return cache.get(rs, 'users', None, lambda: [
        r[1] for r in (rs.execute_query(sql.GET_ALL_USERS) or [])])


def search_names(names, search='', limit=50):
    """Server-side filter for picker options (names are cached)."""
    s = (search or '').strip().lower()
    hits = [n for n in names if s in n.lower()] if s else list(names)
    return hits[:limit], len(hits)


def schema_relations(rs, schema, search='', limit=RELATIONS_LIMIT):
    """One schema's tables/views/functions/procedures in ONE query.

    Returns {'tables': [...], 'views': [...], 'functions': [...],
    'procedures': [...], 'truncated': bool}. Unsearched results are
    cached; searched picker queries go straight to the cluster with
    the pattern pushed into SQL.
    """
    def load():
        pat = like_pattern(search)
        rows = rs.execute_query(
            sql.GET_SCHEMA_RELATIONS,
            (rs.name, schema, pat, rs.name, schema, pat, limit)) or []
        rel = {'tables': [], 'views': [], 'functions': [],
               'procedures': [], 'truncated': len(rows) >= limit}
        key = {'TABLE': 'tables', 'VIEW': 'views',
               'FUNCTION': 'functions', 'PROCEDURE': 'procedures'}
        for _schema, name, kind in rows:
            if kind in key:
                rel[key[kind]].append(name)
        return rel
    if search:
        return load()
    return cache.get(rs, 'relations', schema, load)


def object_type_lookup(rs, schema):
    """{object_name: type} for one schema, from cached relations.

    Replaces determine_object_type's per-privilege list scans and
    fallback queries during save-privileges.
    """
    rel = schema_relations(rs, schema)
    lookup = {}
    for kind, names in (('TABLE', rel['tables']), ('VIEW', rel['views']),
                        ('FUNCTION', rel['functions']),
                        ('PROCEDURE', rel['procedures'])):
        for n in names:
            lookup.setdefault(n, kind)
    return lookup
