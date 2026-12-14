"""Bulk privileges and default privileges (milestone 5).

Replaces the old dead RedshiftPrivileges stub (it called a
nonexistent ``redshift.query``). Everything here generates exact
Redshift DCL, validated through redshift.sanitize allowlists, and
records failures on ``rs.last_error`` instead of swallowing them.

Bulk ergonomics:
    GRANT SELECT ON ALL TABLES IN SCHEMA sales TO alice;
    GRANT USAGE ON SCHEMA sales TO ROLE analysts;
    REVOKE SELECT ON ALL TABLES IN SCHEMA sales FROM GROUP grp;

Default privileges (apply to objects created later by the owner):
    ALTER DEFAULT PRIVILEGES FOR USER etl IN SCHEMA sales
        GRANT SELECT ON TABLES TO alice;
    ALTER DEFAULT PRIVILEGES FOR ROLE etl_role IN SCHEMA sales
        REVOKE SELECT ON TABLES FROM ROLE analysts;
"""
import redshift.sql_queries as sql
from redshift.database import Redshift, record_error
from redshift.sanitize import (
    validate_choice, validate_identifier,
    assert_not_system_role, assert_not_system_user,
)

GRANTEE_TYPES = {'USER', 'ROLE', 'GROUP'}
ACTIONS = {'GRANT', 'REVOKE'}

# Bulk scopes: whole schema, or every table in it.
BULK_SCOPES = {'SCHEMA', 'ALL_TABLES'}
TABLE_PRIVILEGES = {'SELECT', 'INSERT', 'UPDATE', 'DELETE',
                    'REFERENCES', 'ALL'}
SCHEMA_PRIVILEGES = {'USAGE', 'CREATE', 'ALL'}

# Default-privilege object kinds and the privileges each accepts.
DEFAULT_OBJECT_KINDS = {'TABLES', 'FUNCTIONS', 'PROCEDURES'}
DEFAULT_TABLE_PRIVILEGES = TABLE_PRIVILEGES
DEFAULT_EXECUTE_PRIVILEGES = {'EXECUTE', 'ALL'}

OWNER_TYPES = {'USER', 'ROLE'}


def grantee_clause(grantee_type: str, grantee_name: str) -> str:
    """'alice' / 'ROLE analysts' / 'GROUP grp', validated + guarded."""
    gtype = validate_choice(grantee_type, GRANTEE_TYPES, 'grantee_type')
    name = validate_identifier(grantee_name)
    if gtype == 'USER':
        assert_not_system_user(user_name=name)
        return name
    if gtype == 'ROLE':
        assert_not_system_role(name)
        return f'ROLE {name}'
    return f'GROUP {name}'


def bulk_privilege_sql(action: str, privilege: str, scope: str,
                       schema_name: str, grantee_type: str,
                       grantee_name: str) -> str:
    """Exact GRANT/REVOKE for a whole schema or all its tables."""
    act = validate_choice(action, ACTIONS, 'action')
    scp = validate_choice(scope, BULK_SCOPES, 'scope')
    schema = validate_identifier(schema_name)
    allowed = SCHEMA_PRIVILEGES if scp == 'SCHEMA' else TABLE_PRIVILEGES
    priv = validate_choice(privilege, allowed, 'privilege_type')
    grantee = grantee_clause(grantee_type, grantee_name)
    target = (f'ON SCHEMA {schema}' if scp == 'SCHEMA'
              else f'ON ALL TABLES IN SCHEMA {schema}')
    prep = 'TO' if act == 'GRANT' else 'FROM'
    return f'{act} {priv} {target} {prep} {grantee};'


def apply_bulk_privilege(rs: Redshift, action: str, privilege: str,
                         scope: str, schema_name: str,
                         grantee_type: str, grantee_name: str) -> bool:
    try:
        stmt = bulk_privilege_sql(action, privilege, scope, schema_name,
                                  grantee_type, grantee_name)
        return rs.execute_cmd(stmt)
    except Exception as e:
        record_error(rs, e)
        return False


def default_privileges_sql(action: str, privilege: str, schema_name: str,
                           grantee_type: str, grantee_name: str,
                           owner_type: str = 'USER',
                           owner_name: str = None,
                           object_kind: str = 'TABLES') -> str:
    """Exact ALTER DEFAULT PRIVILEGES statement.

    owner_name is the user/role whose future objects the default
    applies to; omit it to use the connected user's defaults.
    """
    act = validate_choice(action, ACTIONS, 'action')
    kind = validate_choice(object_kind, DEFAULT_OBJECT_KINDS,
                           'object_kind')
    allowed = (DEFAULT_TABLE_PRIVILEGES if kind == 'TABLES'
               else DEFAULT_EXECUTE_PRIVILEGES)
    priv = validate_choice(privilege, allowed, 'privilege_type')
    schema = validate_identifier(schema_name)
    grantee = grantee_clause(grantee_type, grantee_name)

    stmt = 'ALTER DEFAULT PRIVILEGES'
    if owner_name:
        otype = validate_choice(owner_type, OWNER_TYPES, 'owner_type')
        owner = validate_identifier(owner_name)
        if otype == 'USER':
            assert_not_system_user(user_name=owner)
        else:
            assert_not_system_role(owner)
        stmt += f' FOR {otype} {owner}'
    prep = 'TO' if act == 'GRANT' else 'FROM'
    stmt += (f' IN SCHEMA {schema} {act} {priv} ON {kind} '
             f'{prep} {grantee};')
    return stmt


def apply_default_privileges(rs: Redshift, action: str, privilege: str,
                             schema_name: str, grantee_type: str,
                             grantee_name: str, owner_type: str = 'USER',
                             owner_name: str = None,
                             object_kind: str = 'TABLES') -> bool:
    try:
        stmt = default_privileges_sql(
            action, privilege, schema_name, grantee_type, grantee_name,
            owner_type=owner_type, owner_name=owner_name,
            object_kind=object_kind)
        return rs.execute_cmd(stmt)
    except Exception as e:
        record_error(rs, e)
        return False


def get_default_privileges(rs: Redshift, grantee_name: str = None) -> list:
    """Current default privileges from SVV_DEFAULT_PRIVILEGES,
    optionally filtered to one grantee (user/role/group name)."""
    try:
        if grantee_name:
            results = rs.execute_query(
                sql.GET_DEFAULT_PRIVILEGES_BY_GRANTEE, (grantee_name,))
        else:
            results = rs.execute_query(sql.GET_DEFAULT_PRIVILEGES)
        cols = ['schema_name', 'owner_name', 'grantee_name',
                'grantee_type', 'privilege_type', 'admin_option']
        return [dict(zip(cols, row)) for row in results] if results else []
    except Exception as e:
        record_error(rs, e)
        return []


def diff_privileges(current, selected, loaded_schemas=None):
    """(to_grant, to_revoke) between DB privileges and form selection.

    Set-based (was O(n*m) nested loops). Crucially, revocation is
    scoped to ``loaded_schemas`` -- the schemas actually rendered in
    the submitted form. With lazy schema tabs (M6) the form only
    contains one schema at a time; diffing against *all* current
    privileges would revoke everything in schemas the admin never
    opened. ``loaded_schemas=None`` keeps the old all-schemas diff
    for callers that really rendered everything.
    """
    def key(p):
        return (p['schema_name'], p['object_name'], p['privilege_type'])
    selected_keys = {key(p) for p in selected}
    current_keys = {key(p) for p in current}
    to_grant = [p for p in selected if key(p) not in current_keys]
    to_revoke = [p for p in current
                 if key(p) not in selected_keys
                 and (loaded_schemas is None
                      or p['schema_name'] in loaded_schemas)]
    return to_grant, to_revoke
