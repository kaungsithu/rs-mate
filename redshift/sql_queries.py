# Static queries
#
# NOTE: queries are executed with pyformat parameters (%s placeholders),
# so a literal percent sign in SQL must be written as %% (e.g. the
# 'pg_%%' LIKE patterns below). A bare % crashes client-side formatting.

"""_summary_
|     Column name | Data type | Description                                       |
| --------------- | --------- | ------------------------------------------------- |
| usename         | name      | The username.                                     |
| usesysid        | integer   | The user ID.                                      |
| usecreatedb     | boolean   | True if the user can create databases.            |
| usesuper        | boolean   | True if the user is a superuser.                  |
| usecatupd       | boolean   | True if the user can update system catalogs.      |
| passwd          | text      | The password.                                     |
| valuntil        | abstime   | The password's expiration date and time.          |
| useconfig       | text[]    | The session defaults for run-time variables.      |
| useconnlimit    | text      | The number of connections that the user can open. |
|                 |           |                                                   |
"""
GET_ALL_USERS = """
                    SELECT 
                        usesysid                        AS user_id,
                        usename                         AS user_name, 
                        usesuper                        AS super_user, 
                        usecreatedb                     AS can_create_db, 
                        usecatupd                       AS can_update_catalog,
                        valuntil::timestamp::varchar    AS password_expiry,
                        useconfig                       AS session_defaults,
                        useconnlimit                    AS connection_limit
                    FROM pg_user_info
                    ORDER BY usesysid;
                """


GET_ALL_USER_ROLES = """
                    SELECT 
                        user_id, role_name
                    FROM svv_user_grants;
                """

# Dynamic queries with placeholders
GET_USER_GROUPS = """
                    SELECT 
                        groname AS group_name
                    FROM pg_group
                    WHERE %s = ANY(grolist);
                """

GET_USER_ROLES = """
                    SELECT 
                        role_name
                    FROM svv_user_grants
                    WHERE user_id = %s;
                """

GET_SVV_USER_INFO = """ 
                        SELECT 
                            syslog_access,
                            session_timeout,
                            TO_CHAR(last_ddl_timestamp, 'yyyy-MM-dd HH:mm:ss') AS last_ddl_time
                        FROM SVV_USER_INFO
                        WHERE user_id = %s;
                    """

GET_USER_INFO = """
                    SELECT 
                        usename                         AS user_name, 
                        usesysid                        AS user_id,
                        usesuper                        AS super_user, 
                        usecreatedb                     AS can_create_db, 
                        usecatupd                       AS can_update_catalog,
                        valuntil::timestamp::varchar    AS password_expiry,
                        useconfig                       AS session_defaults,
                        useconnlimit                    AS connection_limit
                    FROM pg_user_info
                    WHERE usesysid = %s;
                """

GET_USER_INFO_BY_NAME = """
                    SELECT 
                        usename                         AS user_name, 
                        usesysid                        AS user_id,
                        usesuper                        AS super_user, 
                        usecreatedb                     AS can_create_db, 
                        usecatupd                       AS can_update_catalog,
                        valuntil::timestamp::varchar    AS password_expiry,
                        useconfig                       AS session_defaults,
                        useconnlimit                    AS connection_limit
                    FROM pg_user_info
                    WHERE usename = %s;
                """



GET_ALL_GROUPS = """ 
                    SELECT groname AS group_name FROM pg_group;
                """

GET_GROUP_INFO = """
                    SELECT groname AS group_name FROM pg_group WHERE groname = %s;
                """

GET_GROUP_USERS = """
                    SELECT 
                        u.usename AS user_name
                    FROM pg_user u
                    JOIN pg_group g ON u.usesysid = ANY(g.grolist)
                    WHERE g.groname = %s
                    ORDER BY u.usename;
                """
            
GET_ALL_ROLES = """
                    SELECT role_id, role_name, role_owner FROM svv_roles ORDER BY role_id;
                """

# Role queries
GET_ROLE_INFO = """
                    SELECT role_name FROM svv_roles WHERE role_name = %s;
                """

GET_ALL_ROLE_USERS = """
                    SELECT role_name, user_name 
                    FROM svv_user_grants;
                """

GET_ROLE_USERS = """
                    SELECT user_name 
                    FROM svv_user_grants 
                    WHERE role_name = %s;
                """

GET_ALL_ROLE_NESTED_ROLES = """
                    SELECT role_name, granted_role_name 
                    FROM svv_role_grants;
                """

GET_ROLE_NESTED_ROLES = """
                    SELECT granted_role_name 
                    FROM svv_role_grants 
                    WHERE role_name = %s;
                """

GET_ROLE_PRIVILEGES = """
                    SELECT 
                        p.namespace_name, 
                        p.relation_name, 
                        (CASE WHEN t.table_type = 'BASE TABLE' THEN 'TABLE'
                            ELSE 'VIEW' 
                        END) AS relation_type, 
                        p.privilege_type, 
                        p.admin_option 
                    FROM svv_relation_privileges p
                    INNER JOIN svv_tables t 
                        ON t.table_schema = p.namespace_name
                        AND t.table_name = p.relation_name
                    WHERE t.table_catalog = %s
                      AND t.table_schema NOT LIKE 'pg_%%' 
                      AND t.table_schema NOT LIKE 'information_schema'
                      AND t.table_schema <> 'public'
                      AND t.table_type IN ('BASE TABLE', 'VIEW')
                      AND p.identity_type = 'role'
                      AND p.identity_name = %s
                    UNION ALL 
                    SELECT 
                        p.namespace_name, 
                        p.function_name, 
                        (CASE WHEN f.function_type IN ('REGULAR FUNCTION', 'AGGREGATE FUNCTION') THEN 'FUNCTION'
                            ELSE 'PROCEDURE' 
                        END) AS relation_type, 
                        p.privilege_type, 
                        p.admin_option 
                    FROM svv_function_privileges p
                    INNER JOIN svv_redshift_functions f 
                        ON f.schema_name = p.namespace_name
                        AND f.function_name = p.function_name
                    WHERE f.database_name = %s
                      AND f.function_type IN ('REGULAR FUNCTION', 'AGGREGATE FUNCTION', 'STORED PROCEDURE')
                      AND f.schema_name NOT LIKE 'pg_%%'
                      AND f.schema_name NOT LIKE 'information_schema'
                      AND f.schema_name <> 'public'
                      AND identity_type = 'role'
                      AND identity_name = %s;
                """

GET_USER_PRIVILEGES_BY_NAME = """
                    SELECT 
                        p.namespace_name, 
                        p.relation_name, 
                        (CASE WHEN t.table_type = 'BASE TABLE' THEN 'TABLE'
                            ELSE 'VIEW' 
                        END) AS relation_type, 
                        p.privilege_type, 
                        p.admin_option 
                    FROM svv_relation_privileges p
                    INNER JOIN svv_tables t 
                        ON t.table_schema = p.namespace_name
                        AND t.table_name = p.relation_name
                    WHERE t.table_catalog = %s
                      AND t.table_schema NOT LIKE 'pg_%%' 
                      AND t.table_schema NOT LIKE 'information_schema'
                      AND t.table_schema <> 'public'
                      AND t.table_type IN ('BASE TABLE', 'VIEW')
                      AND p.identity_type = 'user'
                      AND p.identity_name = %s
                    UNION ALL 
                    SELECT 
                        p.namespace_name, 
                        p.function_name, 
                        (CASE WHEN f.function_type IN ('REGULAR FUNCTION', 'AGGREGATE FUNCTION') THEN 'FUNCTION'
                            ELSE 'PROCEDURE' 
                        END) AS relation_type, 
                        p.privilege_type, 
                        p.admin_option 
                    FROM svv_function_privileges p
                    INNER JOIN svv_redshift_functions f 
                        ON f.schema_name = p.namespace_name
                        AND f.function_name = p.function_name
                    WHERE f.database_name = %s
                      AND f.function_type IN ('REGULAR FUNCTION', 'AGGREGATE FUNCTION', 'STORED PROCEDURE')
                      AND f.schema_name NOT LIKE 'pg_%%'
                      AND f.schema_name NOT LIKE 'information_schema'
                      AND f.schema_name <> 'public'
                      AND identity_type = 'user'
                      AND identity_name = %s;
                """

GET_ALL_SCHEMAS = """
                    SELECT schema_name 
                    FROM svv_all_schemas
                    WHERE schema_name NOT LIKE 'pg_%%' 
                      AND schema_name NOT LIKE 'information_schema'
                      AND schema_name <> 'public'
                      AND database_name = %s
                    ORDER BY schema_name;
                """

GET_SCHEMA_TABLES = """
                    SELECT table_name 
                    FROM svv_tables
                    WHERE table_catalog = %s
                      AND table_schema = %s 
                      AND table_type = 'BASE TABLE'
                    ORDER BY table_name;
                """

GET_SCHEMA_VIEWS = """
                    SELECT table_name 
                    FROM svv_tables
                    WHERE table_catalog = %s
                      AND table_schema = %s 
                      AND table_type = 'VIEW'
                    ORDER BY table_name;
                """

GET_SCHEMA_FUNCTIONS = """
                    SELECT function_name 
                    FROM svv_redshift_functions
                    WHERE database_name = %s
                      AND schema_name = %s 
                      AND function_type IN ('REGULAR FUNCTION', 'AGGREGATE FUNCTION')
                    ORDER BY function_name;
                """

GET_SCHEMA_PROCEDURES = """
                    SELECT function_name 
                    FROM svv_redshift_functions
                    WHERE database_name = %s
                      AND schema_name = %s 
                      AND function_type = 'STORED PROCEDURE'
                    ORDER BY function_name;
                """

# ===== Privileges =====

GET_USER_PRIVILEGES = """
                    SELECT 
                        COALESCE(s.namespace_name, d.schema_name, r.namespace_name) AS schema_name,
                        r.relation_name                                             AS rel_name,
                        s.privilege_type                                            AS schema_priv,
                        d.privilege_type                                            AS default_priv,
                        r.privilege_type                                            AS rel_priv,
                        d.owner_id                                                  AS dpriv_owner_id,
                        d.owner_name                                                AS dpriv_owner_name,
                        COALESCE(s.identity_id, d.grantee_id, r.identity_id)        AS id,
                        COALESCE(s.identity_name, d.grantee_name, r.identity_name)  AS id_name,
                        COALESCE(s.identity_type, d.grantee_type, r.identity_type)  AS id_type,
                        s.admin_option                                              AS schema_admin,
                        d.admin_option                                              AS dpriv_admin,
                        r.admin_option                                              AS rel_admin
                    FROM svv_schema_privileges s
                    FULL OUTER JOIN svv_default_privileges d 
                        ON  d.grantee_id    = s.identity_id
                        AND d.schema_name   = s.namespace_name
                    FULL OUTER JOIN svv_relation_privileges r 
                        ON  r.identity_id   = s.identity_id
                        AND r.namespace_name = s.namespace_name
                    WHERE  s.identity_id    = %s
                        OR d.grantee_id     = %s
                        OR r.identity_id    = %s;
                    """

GET_DEFAULT_PRIVILEGES = """
                    SELECT
                        schema_name,
                        owner_name,
                        grantee_name,
                        grantee_type,
                        privilege_type,
                        admin_option
                    FROM svv_default_privileges
                    ORDER BY schema_name, owner_name, grantee_name,
                             privilege_type;
                """

GET_DEFAULT_PRIVILEGES_BY_GRANTEE = """
                    SELECT
                        schema_name,
                        owner_name,
                        grantee_name,
                        grantee_type,
                        privilege_type,
                        admin_option
                    FROM svv_default_privileges
                    WHERE grantee_name = %s
                    ORDER BY schema_name, owner_name, privilege_type;
                """

# ===== M6: pagination, search, batched badges, batched relations =====
# Search patterns are bound parameters (escaped in catalog.like_pattern);
# LIMIT/OFFSET are bound too, so page size is server-enforced.

GET_USERS_PAGE = """
                    SELECT usesysid, usename, usesuper, usecreatedb,
                           usecatupd, valuntil::timestamp::varchar,
                           useconfig, useconnlimit
                    FROM pg_user_info
                    WHERE usename ILIKE %s ESCAPE '\\'
                    ORDER BY usename
                    LIMIT %s OFFSET %s;
                """
COUNT_USERS = """
                    SELECT COUNT(*) FROM pg_user_info
                    WHERE usename ILIKE %s ESCAPE '\\';
                """
GET_ROLES_PAGE = """
                    SELECT role_id, role_name, role_owner FROM svv_roles
                    WHERE role_name ILIKE %s ESCAPE '\\'
                    ORDER BY role_name
                    LIMIT %s OFFSET %s;
                """
COUNT_ROLES = """
                    SELECT COUNT(*) FROM svv_roles
                    WHERE role_name ILIKE %s ESCAPE '\\';
                """
GET_GROUPS_PAGE = """
                    SELECT groname FROM pg_group
                    WHERE groname ILIKE %s ESCAPE '\\'
                    ORDER BY groname
                    LIMIT %s OFFSET %s;
                """
COUNT_GROUPS = """
                    SELECT COUNT(*) FROM pg_group
                    WHERE groname ILIKE %s ESCAPE '\\';
                """
GET_SCHEMAS_PAGE = """
                    SELECT schema_name FROM svv_all_schemas
                    WHERE schema_name NOT LIKE 'pg_%%'
                      AND schema_name NOT LIKE 'information_schema'
                      AND schema_name <> 'public'
                      AND database_name = %s
                      AND schema_name ILIKE %s ESCAPE '\\'
                    ORDER BY schema_name
                    LIMIT %s OFFSET %s;
                """
COUNT_SCHEMAS = """
                    SELECT COUNT(*) FROM svv_all_schemas
                    WHERE schema_name NOT LIKE 'pg_%%'
                      AND schema_name NOT LIKE 'information_schema'
                      AND schema_name <> 'public'
                      AND database_name = %s
                      AND schema_name ILIKE %s ESCAPE '\\';
                """

# Batched badge lookups for one page of rows. {placeholders} is built
# from the page size only (%s,%s,...); values stay bound parameters.
GET_USER_GROUPS_BATCH = """
                    SELECT u.usesysid, g.groname
                    FROM pg_user u
                    JOIN pg_group g ON u.usesysid = ANY(g.grolist)
                    WHERE u.usesysid IN ({placeholders})
                    ORDER BY g.groname;
                """
GET_USER_ROLES_BATCH = """
                    SELECT user_id, role_name FROM svv_user_grants
                    WHERE user_id IN ({placeholders})
                    ORDER BY role_name;
                """
GET_ROLE_USERS_BATCH = """
                    SELECT role_name, user_name FROM svv_user_grants
                    WHERE role_name IN ({placeholders})
                    ORDER BY user_name;
                """
GET_ROLE_NESTED_BATCH = """
                    SELECT role_name, granted_role_name
                    FROM svv_role_grants
                    WHERE role_name IN ({placeholders})
                    ORDER BY granted_role_name;
                """
GET_GROUP_USERS_BATCH = """
                    SELECT g.groname, u.usename
                    FROM pg_user u
                    JOIN pg_group g ON u.usesysid = ANY(g.grolist)
                    WHERE g.groname IN ({placeholders})
                    ORDER BY u.usename;
                """

# One schema's relations in ONE query (was 4 queries x every schema).
# Search + LIMIT keep a 10,000-table schema from flooding the page;
# the object picker searches server-side for anything beyond the cap.
GET_SCHEMA_RELATIONS = """
                    SELECT table_schema, table_name,
                           CASE WHEN table_type = 'BASE TABLE'
                                THEN 'TABLE' ELSE 'VIEW' END
                    FROM svv_tables
                    WHERE table_catalog = %s AND table_schema = %s
                      AND table_type IN ('BASE TABLE', 'VIEW')
                      AND table_name ILIKE %s ESCAPE '\\'
                    UNION ALL
                    SELECT schema_name, function_name,
                           CASE WHEN function_type = 'STORED PROCEDURE'
                                THEN 'PROCEDURE' ELSE 'FUNCTION' END
                    FROM svv_redshift_functions
                    WHERE database_name = %s AND schema_name = %s
                      AND function_type IN ('REGULAR FUNCTION',
                          'AGGREGATE FUNCTION', 'STORED PROCEDURE')
                      AND function_name ILIKE %s ESCAPE '\\'
                    ORDER BY 3, 2
                    LIMIT %s;
                """
