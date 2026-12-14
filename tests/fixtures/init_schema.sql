-- Redshift Emulator Schema for Local Testing
-- This file creates system catalog views and tables that mimic Redshift's structure


-- Create pg_user_info view (mimics Redshift's pg_user_info system view)
CREATE TABLE _pg_users (
    usesysid INTEGER PRIMARY KEY,
    usename TEXT NOT NULL UNIQUE,
    usesuper BOOLEAN NOT NULL DEFAULT FALSE,
    usecreatedb BOOLEAN NOT NULL DEFAULT FALSE,
    usecanlogin BOOLEAN NOT NULL DEFAULT TRUE,
    usecreaterole BOOLEAN NOT NULL DEFAULT FALSE,
    valuntil TIMESTAMP WITHOUT TIME ZONE,
    useconfig TEXT[],
    usecatupd BOOLEAN NOT NULL DEFAULT FALSE,
    useconnlimit INTEGER NOT NULL DEFAULT 0
);

CREATE VIEW pg_user_info AS
    SELECT usesysid, usename, usesuper, usecreatedb, usecanlogin, usecreaterole,
           valuntil, useconfig, usecatupd, useconnlimit
    FROM _pg_users
    ORDER BY usesysid;

-- pg_user (used by GET_GROUP_USERS). NOTE: tests connect with
-- search_path=public,pg_catalog so this view and pg_group below shadow
-- the real pg_catalog relations, like Redshift's catalog does.
CREATE VIEW pg_user AS
    SELECT usesysid, usename FROM _pg_users;

-- Create svv_roles view (mimics Redshift's role system view)
CREATE TABLE _svv_roles (
    role_id INTEGER PRIMARY KEY,
    role_name TEXT NOT NULL UNIQUE,
    super BOOLEAN NOT NULL DEFAULT FALSE,
    create_db BOOLEAN NOT NULL DEFAULT FALSE,
    create_user BOOLEAN NOT NULL DEFAULT FALSE,
    role_owner TEXT NOT NULL DEFAULT 'admin'
);

CREATE VIEW svv_roles AS
    SELECT role_id, role_name, super, create_db, create_user, role_owner
    FROM _svv_roles
    ORDER BY role_id;

-- Create pg_group view (mimics Redshift's group system)
CREATE TABLE _pg_groups (
    grosysid INTEGER PRIMARY KEY,
    groname TEXT NOT NULL UNIQUE,
    grolist INTEGER[] DEFAULT ARRAY[]::INTEGER[]
);

CREATE VIEW pg_group AS
    SELECT grosysid, groname, grolist
    FROM _pg_groups
    ORDER BY grosysid;

-- Create role_grants table (tracks role membership)
CREATE TABLE _role_grants (
    role_id INTEGER NOT NULL,
    member_id INTEGER NOT NULL,
    PRIMARY KEY (role_id, member_id),
    FOREIGN KEY (role_id) REFERENCES _svv_roles(role_id) ON DELETE CASCADE,
    FOREIGN KEY (member_id) REFERENCES _pg_users(usesysid) ON DELETE CASCADE
);

-- Create user_group_membership table
CREATE TABLE _user_group_membership (
    user_id INTEGER NOT NULL,
    group_id INTEGER NOT NULL,
    PRIMARY KEY (user_id, group_id),
    FOREIGN KEY (user_id) REFERENCES _pg_users(usesysid) ON DELETE CASCADE,
    FOREIGN KEY (group_id) REFERENCES _pg_groups(grosysid) ON DELETE CASCADE
);

-- Nested role grants (role granted to another role)
CREATE TABLE _role_nested_grants (
    role_id INTEGER NOT NULL REFERENCES _svv_roles(role_id) ON DELETE CASCADE,
    granted_role_id INTEGER NOT NULL REFERENCES _svv_roles(role_id) ON DELETE CASCADE,
    PRIMARY KEY (role_id, granted_role_id)
);

-- Create svv_role_grants view. The app reads granted_role_name for nested
-- roles (GET_ROLE_NESTED_ROLES); member_* columns cover user grants.
CREATE VIEW svv_role_grants AS
    SELECT rg.role_id, rg.member_id, u.usename AS member_name, r.role_name,
           NULL::TEXT AS granted_role_name
    FROM _role_grants rg
    JOIN _pg_users u ON u.usesysid = rg.member_id
    JOIN _svv_roles r ON r.role_id = rg.role_id
    UNION ALL
    SELECT ng.role_id, NULL::INTEGER, NULL::TEXT, r.role_name,
           gr.role_name AS granted_role_name
    FROM _role_nested_grants ng
    JOIN _svv_roles r ON r.role_id = ng.role_id
    JOIN _svv_roles gr ON gr.role_id = ng.granted_role_id;

-- Create svv_user_grants view (users granted to roles)
CREATE VIEW svv_user_grants AS
    SELECT rg.role_id, rg.member_id as user_id, u.usename,
           u.usename AS user_name, r.role_name
    FROM _role_grants rg
    JOIN _pg_users u ON u.usesysid = rg.member_id
    JOIN _svv_roles r ON r.role_id = rg.role_id;

-- Create schemas and schema information
CREATE TABLE _schema_info (
    schema_id INTEGER PRIMARY KEY,
    schema_name TEXT NOT NULL UNIQUE,
    schema_owner INTEGER NOT NULL REFERENCES _pg_users(usesysid)
);

-- Create relation types table (tables, views, functions, procedures)
CREATE TABLE _relation_types (
    relid INTEGER PRIMARY KEY,
    relname TEXT NOT NULL,
    relnamespace INTEGER NOT NULL REFERENCES _schema_info(schema_id),
    relkind CHAR(1) NOT NULL,  -- r=table, v=view, f=foreign table, c=composite, m=materialized view, p=partitioned
    relowner INTEGER NOT NULL REFERENCES _pg_users(usesysid)
);

-- Create privilege information table
CREATE TABLE _svv_relation_privileges (
    schema_id INTEGER NOT NULL,
    schema_name TEXT NOT NULL,
    table_id INTEGER NOT NULL,
    table_name TEXT NOT NULL,
    grantee TEXT NOT NULL,
    privilege_type TEXT NOT NULL,
    is_grantable BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (schema_id, table_id, grantee, privilege_type)
);

-- Column shape matches the app's privilege queries (namespace_name,
-- relation_name, identity_*, admin_option) while keeping the legacy
-- emulator columns for older tests.
CREATE VIEW svv_relation_privileges AS
    SELECT schema_id, schema_name, table_id, table_name, grantee,
           privilege_type, is_grantable,
           schema_name AS namespace_name,
           table_name AS relation_name,
           is_grantable AS admin_option,
           'user'::TEXT AS identity_type,
           grantee AS identity_name,
           (SELECT usesysid FROM _pg_users u WHERE u.usename = grantee)
               AS identity_id
    FROM _svv_relation_privileges;

-- Modern SVV catalog views the app queries, derived from seed tables.
CREATE VIEW svv_all_schemas AS
    SELECT 'dev'::TEXT AS database_name, schema_name FROM _schema_info;

CREATE VIEW svv_tables AS
    SELECT 'dev'::TEXT AS table_catalog, si.schema_name AS table_schema,
           rt.relname AS table_name,
           CASE rt.relkind WHEN 'v' THEN 'VIEW' ELSE 'BASE TABLE' END
               AS table_type
    FROM _relation_types rt
    JOIN _schema_info si ON si.schema_id = rt.relnamespace
    WHERE rt.relkind IN ('r', 'v');

CREATE VIEW svv_redshift_functions AS
    SELECT 'dev'::TEXT AS database_name, si.schema_name,
           rt.relname AS function_name,
           'REGULAR FUNCTION'::TEXT AS function_type
    FROM _relation_types rt
    JOIN _schema_info si ON si.schema_id = rt.relnamespace
    WHERE rt.relkind = 'f';

CREATE VIEW svv_function_privileges AS
    SELECT NULL::TEXT AS namespace_name, NULL::TEXT AS function_name,
           NULL::TEXT AS privilege_type, FALSE AS admin_option,
           NULL::TEXT AS identity_type, NULL::TEXT AS identity_name
    WHERE FALSE;

CREATE VIEW svv_schema_privileges AS
    SELECT NULL::TEXT AS namespace_name, NULL::TEXT AS privilege_type,
           FALSE AS admin_option, NULL::INTEGER AS identity_id,
           NULL::TEXT AS identity_name, NULL::TEXT AS identity_type
    WHERE FALSE;

CREATE VIEW svv_default_privileges AS
    SELECT NULL::TEXT AS schema_name, NULL::TEXT AS privilege_type,
           FALSE AS admin_option, NULL::INTEGER AS owner_id,
           NULL::TEXT AS owner_name, NULL::INTEGER AS grantee_id,
           NULL::TEXT AS grantee_name, NULL::TEXT AS grantee_type
    WHERE FALSE;

-- Create user grants view (role/user privilege grants)
CREATE TABLE _user_grants (
    privilege_type TEXT NOT NULL,
    principal_id INTEGER NOT NULL,
    principal_name TEXT NOT NULL,
    object_type TEXT NOT NULL,
    object_id INTEGER NOT NULL,
    object_name TEXT NOT NULL,
    schema_id INTEGER,
    schema_name TEXT,
    PRIMARY KEY (principal_id, object_id, privilege_type)
);

CREATE VIEW svv_user_grants_view AS
    SELECT privilege_type, principal_id, principal_name, object_type, object_id, object_name, schema_id, schema_name
    FROM _user_grants;

-- Ensure system user (ID 1) exists
INSERT INTO _pg_users (usesysid, usename, usesuper, usecreatedb, usecanlogin, usecreaterole)
VALUES (1, 'admin', true, true, true, true)
ON CONFLICT DO NOTHING;

-- Create default schemas
INSERT INTO _schema_info (schema_id, schema_name, schema_owner)
VALUES
    (1, 'public', 1),
    (2, 'pg_internal', 1),
    (3, 'pg_catalog', 1),
    (4, 'information_schema', 1)
ON CONFLICT DO NOTHING;
