"""Synthetic large-catalog benchmark: legacy access patterns vs M6.

Methodology (honest): no real cluster. A FakeCatalog stands in for
Redshift with 2,000 users, 500 roles, 500 groups, 50 schemas and
10,000 tables (200/schema) + views/functions. It counts every
execute_query call and can add a fixed simulated per-query latency
(default 2 ms, roughly a same-region round trip + catalog scan) so
wall time reflects the network-bound cost that made the app slow.
HTML is really rendered (to_xml) so render time/bytes are real.
Legacy numbers replicate the pre-M6 code paths exactly: list pages
rendered every row and fired one htmx badge query per row per badge
column; detail pages fetched tables/views/functions/procedures for
*every* schema (4 queries x schemas) and stuffed them in the session.

Run: python scripts/benchmark_large_catalog.py [--latency-ms 2]
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

N_USERS, N_ROLES, N_GROUPS, N_SCHEMAS = 2000, 500, 500, 50
TABLES_PER_SCHEMA = 200          # 10,000 tables
VIEWS_PER_SCHEMA, FUNCS_PER_SCHEMA = 20, 10


def _unlike(pattern):
    return (str(pattern).strip('%').replace('\\_', '_')
            .replace('\\%', '%').replace('\\\\', '\\').lower())


class FakeCatalog:
    """Counts queries; answers the catalog queries the app issues."""

    def __init__(self, latency_s=0.002):
        self.name = 'dev'
        self.host, self.port, self.user, self.pwd = 'fake', 5439, 'admin', 'x'
        self.sslmode = 'disable'
        self.last_error = None
        self.latency_s = latency_s
        self.query_count = 0
        self.seen = []
        self.users = [(1000 + i, f'user_{i:04d}', False, False, False,
                       None, None, None) for i in range(N_USERS)]
        self.roles = [(200000 + i, f'role_{i:03d}', 'admin')
                      for i in range(N_ROLES)]
        self.groups = [(f'group_{i:03d}',) for i in range(N_GROUPS)]
        self.schemas = [f'schema_{i:02d}' for i in range(N_SCHEMAS)]

    # -- helpers -----------------------------------------------------
    def _page(self, rows, args):
        """Apply trailing (search, limit, offset) style args if present."""
        return rows

    def execute_query(self, query, args=None):
        self.query_count += 1
        self.seen.append((query, args))
        if self.latency_s:
            time.sleep(self.latency_s)
        q = ' '.join(query.split()).lower()
        args = args or ()
        # Paginated/search queries (M6) carry LIMIT %s OFFSET %s and a
        # search pattern arg; detect and slice like the cluster would.
        if 'limit %s offset %s' in q:
            limit, offset = args[-2], args[-1]
            search = _unlike(args[0]) if args else ''
            if 'pg_user_info' in q:
                rows = [u for u in self.users if search in u[1]]
            elif 'svv_roles' in q:
                rows = [r for r in self.roles if search in r[1]]
            elif 'pg_group' in q and 'count' not in q:
                rows = [g for g in self.groups if search in g[0]]
            elif 'svv_tables' in q or 'svv_all_schemas' in q:
                pat = _unlike(args[1]) if len(args) > 3 else search
                rows = [(s,) for s in self.schemas if pat in s]
            else:
                rows = []
            return rows[offset:offset + limit]
        if 'count(*)' in q:
            search = _unlike(args[0]) if args else ''
            if 'pg_user_info' in q:
                n = sum(search in u[1] for u in self.users)
            elif 'svv_roles' in q:
                n = sum(search in r[1] for r in self.roles)
            elif 'pg_group' in q:
                n = sum(search in g[0] for g in self.groups)
            elif 'svv_all_schemas' in q:
                pat = _unlike(args[1]) if len(args) > 1 else search
                n = sum(pat in s for s in self.schemas)
            else:
                n = 0
            return [(n,)]
        if 'from pg_user_info' in q and 'where usesysid' in q:
            return [u for u in self.users if u[0] == args[0]]
        if 'from pg_user_info' in q:
            return list(self.users)
        if 'svv_user_info' in q:
            return [('RESTRICTED', 0, None)]
        if 'in (' in q and 'usesysid, g.groname' in q:
            return [(i, 'group_000') for i in args]
        if 'in (' in q and 'user_id, role_name' in q:
            return [(i, 'role_000') for i in args]
        if 'in (' in q and 'role_name, user_name' in q:
            return [(n, 'user_0000') for n in args]
        if 'in (' in q and 'granted_role_name' in q:
            return [(n, 'role_001') for n in args]
        if 'in (' in q and 'g.groname, u.usename' in q:
            return [(n, 'user_0000') for n in args]
        if 'svv_user_grants' in q and 'where user_id' in q:
            return [('role_000',), ('role_001',)]
        if 'svv_user_grants' in q and 'where role_name' in q:
            return [(f'user_{i:04d}',) for i in range(4)]
        if 'svv_user_grants' in q:  # all role->users / user->roles
            return [(r[1], 'user_0000') for r in self.roles[:50]]
        if 'svv_role_grants' in q and 'where role_name' in q:
            return [('role_001',)]
        if 'svv_role_grants' in q:
            return [(r[1], 'role_001') for r in self.roles[:50]]
        if 'from svv_roles' in q and 'where role_name' in q:
            return [(args[0],)]
        if 'from svv_roles' in q:
            return list(self.roles)
        if 'pg_group' in q and 'any(grolist)' in q and 'join' in q:
            return [(f'user_{i:04d}',) for i in range(4)]
        if 'pg_group' in q and 'any(grolist)' in q:
            return [('group_000',), ('group_001',)]
        if 'pg_group' in q and 'where groname' in q:
            return [(args[0],)]
        if 'pg_group' in q:
            # all groups, or all group->user pairs (join form)
            if 'join' in q or 'usename' in q:
                return [(g[0], 'user_0000') for g in self.groups[:50]]
            return list(self.groups)
        if 'svv_all_schemas' in q:
            return [(s,) for s in self.schemas]
        if 'svv_relation_privileges' in q or 'svv_function_privileges' in q:
            return [(self.schemas[0], 'table_000', 'TABLE', 'SELECT', False)]
        if 'union all' in q and 'svv_tables' in q:
            # batched schema relations (M6): one query, typed rows
            schema = args[1] if len(args) > 1 else self.schemas[0]
            rows = [(schema, f'table_{i:03d}', 'TABLE')
                    for i in range(TABLES_PER_SCHEMA)]
            rows += [(schema, f'view_{i:02d}', 'VIEW')
                     for i in range(VIEWS_PER_SCHEMA)]
            rows += [(schema, f'func_{i:02d}', 'FUNCTION')
                     for i in range(FUNCS_PER_SCHEMA)]
            return rows
        if 'svv_default_privileges' in q:
            return []
        if 'svv_tables' in q and "'base table'" in q:
            return [(f'table_{i:03d}',) for i in range(TABLES_PER_SCHEMA)]
        if 'svv_tables' in q:
            return [(f'view_{i:02d}',) for i in range(VIEWS_PER_SCHEMA)]
        if 'svv_redshift_functions' in q and 'stored procedure' in q:
            return [(f'proc_{i:02d}',) for i in range(5)]
        if 'svv_redshift_functions' in q:
            return [(f'func_{i:02d}',) for i in range(FUNCS_PER_SCHEMA)]
        return []

    def execute_cmd(self, query, args=None):
        return True


def measure(label, fn, fake):
    fake.query_count = 0
    t0 = time.perf_counter()
    html = fn()
    dt = time.perf_counter() - t0
    size = len(html.encode()) if isinstance(html, str) else 0
    print(f'| {label} | {fake.query_count} | {dt*1000:.0f} ms | '
          f'{size/1024:.0f} KB |')
    return fake.query_count, dt, size


def legacy(fake):
    """Pre-M6 access patterns, replicated faithfully."""
    from fasthtml.common import to_xml
    from redshift.user import RedshiftUser
    from redshift.role import RedshiftRole
    from redshift.group import RedshiftGroup
    from components.user import mk_user_table
    from components.role import mk_role_table
    from components.group import mk_group_table

    def users_page():
        users = RedshiftUser.get_all(fake)
        html = to_xml(mk_user_table(users))
        for u in users:  # htmx badge cells, one query each
            RedshiftUser.get_user_groups(u.user_id, fake)
            RedshiftUser.get_user_roles(u.user_id, fake)
        return html

    def roles_page():
        roles = RedshiftRole.get_all(fake)
        html = to_xml(mk_role_table(roles))
        for r in roles:
            RedshiftRole.get_role_users(r.role_name, fake)
            RedshiftRole.get_role_nested_roles(r.role_name, fake)
        return html

    def groups_page():
        groups = RedshiftGroup.get_all(fake)
        html = to_xml(mk_group_table(groups))
        for g in groups:
            RedshiftGroup.get_group_users(g.group_name, fake)
        return html

    def user_detail():
        from redshift.database import Redshift
        rs = Redshift.__new__(Redshift)
        rs.name, rs.host, rs.port, rs.user, rs.pwd = 'dev', 'fake', 5439, 'admin', 'x'
        rs.sslmode, rs.last_error = 'disable', None
        rs.execute_query = fake.execute_query
        user = RedshiftUser.get_user(1000, fake)
        RedshiftUser.get_all_groups(fake)
        RedshiftUser.get_all_roles(fake)
        schemas = [r[0] for r in fake.execute_query(
            'SELECT schema_name FROM svv_all_schemas WHERE database_name = %s',
            ('dev',))]
        relations = {}
        for s in schemas:  # 4 queries per schema, all into session
            relations[s] = {
                'tables': [r[0] for r in fake.execute_query(
                    "SELECT table_name FROM svv_tables WHERE table_catalog=%s "
                    "AND table_schema=%s AND table_type='BASE TABLE'",
                    ('dev', s))],
                'views': [r[0] for r in fake.execute_query(
                    "SELECT table_name FROM svv_tables WHERE table_catalog=%s "
                    "AND table_schema=%s AND table_type='VIEW'", ('dev', s))],
                'functions': [r[0] for r in fake.execute_query(
                    'SELECT function_name FROM svv_redshift_functions '
                    'WHERE database_name=%s AND schema_name=%s', ('dev', s))],
                'procedures': [r[0] for r in fake.execute_query(
                    "SELECT function_name FROM svv_redshift_functions "
                    "WHERE database_name=%s AND schema_name=%s "
                    "AND function_type='STORED PROCEDURE'", ('dev', s))],
            }
        payload = json.dumps(relations)
        return f'user={user.user_name} session_relations={len(payload)}B'

    measure('Legacy users list (all rows + badge queries)', users_page, fake)
    measure('Legacy roles list', roles_page, fake)
    measure('Legacy groups list', groups_page, fake)
    measure('Legacy user detail (all schema relations)', user_detail, fake)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--latency-ms', type=float, default=2.0)
    args = ap.parse_args()
    fake = FakeCatalog(latency_s=args.latency_ms / 1000)
    print(f'Dataset: {N_USERS} users, {N_ROLES} roles, {N_GROUPS} groups, '
          f'{N_SCHEMAS} schemas, {N_SCHEMAS*TABLES_PER_SCHEMA} tables; '
          f'simulated latency {args.latency_ms} ms/query')
    print('| Page | Queries | Wall time | HTML |')
    print('|---|---:|---:|---:|')
    legacy(fake)
    try:
        from benchmark_m6 import run as m6_run  # noqa
    except ImportError:
        pass
    # M6 patterns are measured by tests/unit/test_perf_m6.py and, when
    # available, scripts/benchmark_m6.py against the same fake.
    import importlib.util
    spec = importlib.util.find_spec('redshift.catalog')
    if spec:
        m6(fake)


def m6(fake):
    from fasthtml.common import to_xml
    from redshift import catalog
    from components.user import mk_user_table
    from components.role import mk_role_table
    from components.group import mk_group_table

    def users_page():
        page = catalog.users_page(fake, search='', page=1, per_page=50)
        return to_xml(mk_user_table(page.items, page=page))

    def roles_page():
        page = catalog.roles_page(fake, search='', page=1, per_page=50)
        return to_xml(mk_role_table(page.items, page=page))

    def groups_page():
        page = catalog.groups_page(fake, search='', page=1, per_page=50)
        return to_xml(mk_group_table(page.items, page=page))

    def user_detail():
        from redshift.user import RedshiftUser
        user = RedshiftUser.get_user(1000, fake)
        catalog.group_names(fake)
        catalog.role_names(fake)
        schemas = catalog.schema_names(fake)
        # Lazy: only first schema's relations, one batched query.
        rel = catalog.schema_relations(fake, schemas[0])
        return f'user={user.user_name} first_schema_tables={len(rel["tables"])}'

    measure('M6 users list (page 1, 50/page)', users_page, fake)
    measure('M6 roles list', roles_page, fake)
    measure('M6 groups list', groups_page, fake)
    measure('M6 user detail (lazy first schema)', user_detail, fake)


if __name__ == '__main__':
    main()
