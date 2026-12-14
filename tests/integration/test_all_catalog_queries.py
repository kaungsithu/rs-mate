"""Every catalog query in redshift/sql_queries.py must execute against
the emulator schema. This keeps the emulator honest: if a query gains a
column the emulator lacks (or vice versa), CI fails here instead of the
app failing against a real cluster.
"""
import pytest

from redshift import sql_queries

# Dummy args per query, matching each query's %s placeholders.
QUERY_ARGS = {
    "GET_ALL_USERS": (),
    "GET_ALL_USER_ROLES": (),
    "GET_USER_GROUPS": (101,),
    "GET_USER_ROLES": (101,),
    "GET_SVV_USER_INFO": (101,),  # see xfail note below
    "GET_USER_INFO": (101,),
    "GET_USER_INFO_BY_NAME": ("user1",),
    "GET_ALL_GROUPS": (),
    "GET_GROUP_INFO": ("group_analytics",),
    "GET_GROUP_USERS": ("group_analytics",),
    "GET_ALL_ROLES": (),
    "GET_ROLE_INFO": ("analysts",),
    "GET_ALL_ROLE_USERS": (),
    "GET_ROLE_USERS": ("analysts",),
    "GET_ALL_ROLE_NESTED_ROLES": (),
    "GET_ROLE_NESTED_ROLES": ("analysts",),
    "GET_ROLE_PRIVILEGES": ("dev", "analysts", "dev", "analysts"),
    "GET_USER_PRIVILEGES_BY_NAME": ("dev", "user1", "dev", "user1"),
    "GET_ALL_SCHEMAS": ("dev",),
    "GET_SCHEMA_TABLES": ("dev", "sales"),
    "GET_SCHEMA_VIEWS": ("dev", "sales"),
    "GET_SCHEMA_FUNCTIONS": ("dev", "sales"),
    "GET_SCHEMA_PROCEDURES": ("dev", "sales"),
    "GET_USER_PRIVILEGES": (101, 101, 101),
    "GET_DEFAULT_PRIVILEGES": (),
    "GET_DEFAULT_PRIVILEGES_BY_GRANTEE": ("alice",),
    "GET_USERS_PAGE": ("%%", 50, 0),
    "COUNT_USERS": ("%%",),
    "GET_ROLES_PAGE": ("%%", 50, 0),
    "COUNT_ROLES": ("%%",),
    "GET_GROUPS_PAGE": ("%%", 50, 0),
    "COUNT_GROUPS": ("%%",),
    "GET_SCHEMAS_PAGE": ("dev", "%%", 50, 0),
    "COUNT_SCHEMAS": ("dev", "%%"),
    "GET_USER_GROUPS_BATCH": (101, 102),
    "GET_USER_ROLES_BATCH": (101, 102),
    "GET_ROLE_USERS_BATCH": ("analysts", "admins"),
    "GET_ROLE_NESTED_BATCH": ("analysts", "admins"),
    "GET_GROUP_USERS_BATCH": ("group_analytics", "group_ops"),
    "GET_SCHEMA_RELATIONS": ("dev", "sales", "%%", "dev", "sales", "%%", 300),
}

# SVV_USER_INFO has no emulator view yet; the query is Redshift-only.
# Tracked for the security/core-loop milestones -- xfail, not silent skip.
XFAIL = {"GET_SVV_USER_INFO"}


def _all_query_names():
    return sorted(
        name for name in dir(sql_queries)
        if name.isupper() and isinstance(getattr(sql_queries, name), str)
    )


@pytest.mark.integration
@pytest.mark.parametrize("name", _all_query_names())
def test_catalog_query_executes(name, seeded_db):
    if name in XFAIL:
        pytest.xfail(f"{name}: no emulator view for SVV_USER_INFO yet")
    assert name in QUERY_ARGS, f"add dummy args for new query {name}"
    cursor = seeded_db.cursor()
    try:
        query = getattr(sql_queries, name)
        if '{placeholders}' in query:  # batched IN (...) templates
            n = len(QUERY_ARGS[name])
            query = query.format(placeholders=','.join(['%s'] * n))
        cursor.execute(query, QUERY_ARGS[name])
        cursor.fetchall()
    finally:
        cursor.close()
