import redshift.sql_queries as sql
from redshift.database import Redshift, record_error
from redshift.sanitize import (
    validate_identifier, escape_literal, validate_int,
    validate_object_type, validate_privilege_type, validate_syslog_access,
    assert_not_system_user, is_system_user,
)
from dataclasses import dataclass, field
from typing import Optional, List

# Groups and roles are saved independently (save_groups/save_roles each
# diff only their own section against the DB, and the app merges the
# refreshed section back into the session user without touching the
# other), so editing one can no longer overwrite the other.
@dataclass
class RedshiftUser:
    user_name: str 
    user_id: int 
    super_user: bool
    can_create_db: bool = False
    can_update_catalog: bool = False
    password_expiry: Optional[str] = None
    session_defaults: Optional[list] = None
    connection_limit: Optional[int] = None
    syslog_access: Optional[str] = None
    session_timeout: Optional[int] = None
    last_ddl_time: Optional[str] = None
    password: Optional[str] = None
    groups: list = field(default_factory=list)
    roles: list = field(default_factory=list)
    privileges: List[dict] = field(default_factory=list)

    @property
    def is_system(self) -> bool:
        return is_system_user(self.user_id, self.user_name)

    def update_fields(self, data: dict):
        if data:
            for key, value in data.items():
                    if hasattr(self, key):
                        setattr(self, key, value) 

    @classmethod
    def map_results(cls, results, column_names) -> 'RedshiftUser':
        return [cls(**dict(zip(column_names, row))) for row in results]

    @classmethod
    def get_all(cls, rs: Redshift) -> list:
        """
        get all redshift users
        
        returns:
            list: list of redshift user objects
        """
        try:
            results = rs.execute_query(sql.GET_ALL_USERS)
            cols = ['user_id', 'user_name', 'super_user', 'can_create_db',
                         'can_update_catalog', 'password_expiry', 
                         'session_defaults', 'connection_limit']

            return cls.map_results(results, cols) if results else []
        except Exception as e: 
            record_error(rs, e)
            return []

    @classmethod
    def create_user(cls, u: 'RedshiftUser', rs: Redshift) -> bool:
        """Create a new user in Redshift"""
        try:
            # Validate and sanitize inputs
            user_name = validate_identifier(u.user_name)
            assert_not_system_user(user_name=user_name)
            password = escape_literal(u.password)

            # Build the CREATE USER SQL statement
            create_sql = f"CREATE USER {user_name} PASSWORD {password}"

            # Add user properties
            create_sql += f" {'' if u.super_user else 'NO'}CREATEUSER"
            create_sql += f" {'' if u.can_create_db else 'NO'}CREATEDB"

            if u.connection_limit:
                limit = validate_int(u.connection_limit, 'connection_limit', minimum=1)
                create_sql += f" CONNECTION LIMIT {limit}"

            if u.session_timeout:
                timeout = validate_int(u.session_timeout, 'session_timeout', minimum=1)
                create_sql += f" SESSION TIMEOUT {timeout}"

            if u.syslog_access:
                syslog = validate_syslog_access(u.syslog_access)
                create_sql += f" SYSLOG ACCESS {syslog}"

            if u.password_expiry:
                expiry = escape_literal(u.password_expiry)
                create_sql += f" VALID UNTIL {expiry}"

            create_sql += ";"

            # Execute the SQL command
            if rs.execute_cmd(create_sql):
                # Get the newly created user to get the user_id
                user = cls.get_user(-1, rs, user_name=u.user_name, all_info=False)
                return user if user else None

            return None
        except (ValueError, Exception) as e:
            record_error(rs, e)
            return None

    @staticmethod
    def get_user_groups(user_id, rs: Redshift):
        'Get all groups a user belongs to.'
        results = rs.execute_query(sql.GET_USER_GROUPS, (user_id,))
        return [g[0] for g in results] if results else []
        

    @staticmethod
    def get_user_roles(user_id, rs: Redshift):
        'Get all roles a user belongs to'
        results = rs.execute_query(sql.GET_USER_ROLES, (user_id,))
        return [r[0] for r in results] if results else []

    @staticmethod
    def get_user_privileges(user_name: str, rs: Redshift) -> list:
        """
        Get all privileges for a specific user
        
        Args:
            user_name: The name of the user
            rs: Redshift connection
            
        Returns:
            list: List of privilege dictionaries
        """
        try:
            results = rs.execute_query(sql.GET_USER_PRIVILEGES_BY_NAME, (rs.name, user_name, rs.name, user_name,))
            privileges = []
            
            if results:
                for row in results:
                    privilege = {
                        'schema_name': row[0],
                        'object_name': row[1],
                        'object_type': row[2],
                        'privilege_type': row[3],
                        'is_grantable': row[4]
                    }
                    privileges.append(privilege)
                    
            return privileges
        except Exception as e:
            record_error(rs, e)
            return []

    @staticmethod
    def get_svv_user_info(user_id: int, rs: Redshift) -> dict:
        'Get additional user information. Set to user object and return additional as dict.'
        results = rs.execute_query(sql.GET_SVV_USER_INFO, (user_id,))
        cols = ['syslog_access', 'session_timeout', 'last_ddl_time']
        return dict(zip(cols, results[0])) if results else None

    @classmethod
    def get_user(cls, user_id: int, rs: Redshift, user_name: str = None, all_info: bool = True) -> 'RedshiftUser':
        'Get complete user information'
        query = sql.GET_USER_INFO if user_name is None else sql.GET_USER_INFO_BY_NAME
        param = (user_name,) if user_name is not None else (user_id,)
        results = rs.execute_query(query, param)

        if results:
            user = cls(*results[0])
            if all_info:
                user.update_fields(RedshiftUser.get_svv_user_info(user_id, rs))
                user.groups = RedshiftUser.get_user_groups(user_id, rs)
                user.roles = RedshiftUser.get_user_roles(user_id, rs)
                
                # Get privileges for this user
                user.privileges = cls.get_user_privileges(user.user_name, rs)
        
            return user
        return None

    @staticmethod
    def get_alt_user_sql(ori_user, upd_user) -> str:
        """
        Generates an ALTER USER statement based on the differences between original and updated RedshiftUser objects.

        ALTER USER username [ WITH ] option [, ... ]

        where option is

        CREATEDB | NOCREATEDB
        | CREATEUSER | NOCREATEUSER
        | SYSLOG ACCESS { RESTRICTED | UNRESTRICTED }
        | PASSWORD { 'password' | 'md5hash' | DISABLE }
        [ VALID UNTIL 'expiration_date' ]
        | RENAME TO new_name |
        | CONNECTION LIMIT { limit | UNLIMITED }
        | SESSION TIMEOUT limit | RESET SESSION TIMEOUT
        | SET parameter { TO | = } { value | DEFAULT }
        | RESET parameter
        | EXTERNALID external_id

        Args:
            ori_user: The original RedshiftUser object.
            upd_user: The updated RedshiftUser object.

        Returns:
            The ALTER USER SQL statement, or an empty string if no changes are detected.
        """

        if ori_user.user_id != upd_user.user_id:
            raise ValueError("User IDs must match.")

        user_name = validate_identifier(upd_user.user_name)
        alter_statement = f"ALTER USER {user_name}"
        changes = []

        if ori_user.super_user != upd_user.super_user:
            changes.append(f"{'CREATEUSER' if upd_user.super_user else 'NOCREATEUSER'}")

        if ori_user.can_create_db != upd_user.can_create_db:
            changes.append(f"{'CREATEDB' if upd_user.can_create_db else 'NOCREATEDB'}")

        # if ori_user.can_update_catalog != upd_user.can_update_catalog:
        #     changes.append(f"{'UPDATE CATALOG' if upd_user.can_update_catalog else 'NOUPDATECATALOG'}")

        if ori_user.password_expiry != upd_user.password_expiry:
            if upd_user.password_expiry is None or upd_user.password_expiry.strip() == '':
                changes.append("VALID UNTIL 'infinity'")
            else:
                expiry = escape_literal(upd_user.password_expiry.strip())
                changes.append(f"VALID UNTIL {expiry}")

        # 0 and None both mean UNLIMITED; don't emit a no-op ALTER.
        if (ori_user.connection_limit or 0) != (upd_user.connection_limit or 0):
            if upd_user.connection_limit is None or upd_user.connection_limit == 0:
                changes.append('CONNECTION LIMIT UNLIMITED')
            else:
                limit = validate_int(upd_user.connection_limit,
                                     'connection_limit', minimum=1)
                changes.append(f"CONNECTION LIMIT {limit}")

        if ori_user.syslog_access != upd_user.syslog_access:
            if upd_user.syslog_access is None:
                changes.append('SYSLOG ACCESS RESTRICTED')
            else:
                syslog = validate_syslog_access(upd_user.syslog_access)
                changes.append(f'SYSLOG ACCESS {syslog}')

        if (ori_user.session_timeout or 0) != (upd_user.session_timeout or 0):
            if upd_user.session_timeout is None or upd_user.session_timeout == 0:
                changes.append('RESET SESSION TIMEOUT')
            else:
                timeout = validate_int(upd_user.session_timeout,
                                       'session_timeout', minimum=1)
                changes.append(f'SESSION TIMEOUT {timeout}')

        if not changes:
            return ''  # No changes detected

        return alter_statement + ' ' + ' '.join(changes) + ';'


    def update(self, rs: Redshift) -> bool:
        'Update user info in Redshift'
        try:
            assert_not_system_user(self.user_id, self.user_name)
            ori_user = RedshiftUser.get_user(self.user_id, rs)
            if ori_user is None:
                record_error(rs, ValueError(
                    f'User {self.user_name} (id {self.user_id}) not found'))
                return False
            assert_not_system_user(ori_user.user_id, ori_user.user_name)
            query = RedshiftUser.get_alt_user_sql(ori_user, self)
            if not query:
                return True  # nothing changed; send no SQL
            return rs.execute_cmd(query)
        except Exception as e:
            record_error(rs, e)
            return False

# ===== User Groups ===== 

    @staticmethod
    def get_all_groups(rs: Redshift) -> list:
        'Get all available groups in Redshift'
        try:
            results = rs.execute_query(sql.GET_ALL_GROUPS)
            return [group[0] for group in results] if results else []
        except Exception as e:
            record_error(rs, e)
            return []

    @staticmethod
    def get_save_groups_sqls(user_name: str, ori_groups: list, upd_groups: list) -> list:
        changes = []
        if set(ori_groups or []) != set(upd_groups or []):
            ori_group_set = set(ori_groups)
            upd_group_set = set(upd_groups)

            added_groups = upd_group_set - ori_group_set
            removed_groups = ori_group_set - upd_group_set

            user = validate_identifier(user_name)
            for group in sorted(added_groups):
                group_name = validate_identifier(group)
                changes.append(f'ALTER GROUP {group_name} ADD USER {user};')
            for group in sorted(removed_groups):
                group_name = validate_identifier(group)
                changes.append(f'ALTER GROUP {group_name} DROP USER {user};')

            return changes
        return changes  # [] when nothing changed

    def save_groups(self, rs: Redshift) -> bool:
        try:
            assert_not_system_user(self.user_id, self.user_name)
            ori_groups = RedshiftUser.get_user_groups(self.user_id, rs)
            queries = RedshiftUser.get_save_groups_sqls(self.user_name, ori_groups, self.groups)
            return not queries or all(map(rs.execute_cmd, queries))
        except Exception as e:
            record_error(rs, e)
            return False

# ===== User Roles =====
    @staticmethod
    def get_all_roles(rs: Redshift) -> list:
        'Get all roles available in Redshift'
        try:
            results = rs.execute_query(sql.GET_ALL_ROLES)
            return [role[1] for role in results] if results else []
        except Exception as e:
            record_error(rs, e)
            return []

    @staticmethod
    def get_save_roles_sqls(user_name: str, ori_roles: list, upd_roles: list) -> list:
        changes = []
        if set(ori_roles or []) != set(upd_roles or []):
            ori_role_set = set(ori_roles)
            upd_role_set = set(upd_roles)

            added_roles = upd_role_set - ori_role_set
            removed_roles = ori_role_set - upd_role_set

            user = validate_identifier(user_name)
            for role in sorted(added_roles):
                role_name = validate_identifier(role)
                changes.append(f'GRANT ROLE {role_name} TO {user};')
            for role in sorted(removed_roles):
                role_name = validate_identifier(role)
                changes.append(f'REVOKE ROLE {role_name} FROM {user};')

            return changes
        return changes  # [] when nothing changed

    def save_roles(self, rs: Redshift) -> bool:
        try:
            assert_not_system_user(self.user_id, self.user_name)
            ori_roles = RedshiftUser.get_user_roles(self.user_id, rs)
            queries = RedshiftUser.get_save_roles_sqls(self.user_name, ori_roles, self.roles)
            return not queries or all(map(rs.execute_cmd, queries))
        except Exception as e:
            record_error(rs, e)
            return False
            
    def delete(self, rs: Redshift) -> bool:
        """
        Delete this user from Redshift

        Args:
            rs: Redshift connection

        Returns:
            bool: True if successful, False otherwise
        """
        try:
            # Server-side system-user guard (UI hiding is not enough)
            assert_not_system_user(self.user_id, self.user_name)
            user_name = validate_identifier(self.user_name)

            # Delete user SQL
            delete_sql = f"DROP USER {user_name};"

            # Execute SQL
            return rs.execute_cmd(delete_sql)
        except (ValueError, Exception) as e:
            record_error(rs, e)
            return False


    # ===== Password reset =====
    @staticmethod
    def validate_new_password(password, user_name: str = None) -> str:
        """Redshift password rules (subset enforced client-side so the
        admin gets a clear message instead of a cluster error):
        8-64 chars, upper + lower + digit, not the username."""
        if not isinstance(password, str) or not password:
            raise ValueError('Password is required')
        if '\0' in password:
            raise ValueError('Password cannot contain null bytes')
        if not 8 <= len(password) <= 64:
            raise ValueError('Password must be 8-64 characters')
        if not any(c.isupper() for c in password):
            raise ValueError('Password must contain an uppercase letter')
        if not any(c.islower() for c in password):
            raise ValueError('Password must contain a lowercase letter')
        if not any(c.isdigit() for c in password):
            raise ValueError('Password must contain a digit')
        if user_name and password.lower() == user_name.lower():
            raise ValueError('Password cannot be the username')
        return password

    @staticmethod
    def get_reset_password_sql(user_name: str, new_password: str) -> str:
        user = validate_identifier(user_name)
        RedshiftUser.validate_new_password(new_password, user_name)
        return f"ALTER USER {user} PASSWORD {escape_literal(new_password)};"

    def reset_password(self, new_password: str, rs: Redshift) -> bool:
        """Reset this user's password (ALTER USER ... PASSWORD)."""
        try:
            assert_not_system_user(self.user_id, self.user_name)
            sql = RedshiftUser.get_reset_password_sql(
                self.user_name, new_password)
            return rs.execute_cmd(sql)
        except Exception as e:
            record_error(rs, e)
            return False

    # ===== User Privileges =====
    def grant_privilege(self, schema_name: str, object_name: str, object_type: str,
                       privilege_type: str, rs: Redshift) -> bool:
        """
        Grant a privilege to this user

        Args:
            schema_name: The name of the schema
            object_name: The name of the object
            object_type: The type of the object (TABLE, VIEW, FUNCTION, PROCEDURE)
            privilege_type: The type of privilege (SELECT, INSERT, UPDATE, DELETE, EXECUTE)
            rs: Redshift connection

        Returns:
            bool: True if successful, False otherwise
        """
        try:
            # Validate and sanitize identifiers
            assert_not_system_user(self.user_id, self.user_name)
            schema = validate_identifier(schema_name)
            obj_name = validate_identifier(object_name)
            obj_type = validate_object_type(object_type)
            priv_type = validate_privilege_type(privilege_type)
            user = validate_identifier(self.user_name)

            # Grant privilege SQL
            if obj_type.upper() in ['TABLE', 'VIEW']:
                grant_sql = f"GRANT {priv_type} ON {schema}.{obj_name} TO {user};"
            elif obj_type.upper() in ['FUNCTION', 'PROCEDURE']:
                grant_sql = f"GRANT EXECUTE ON {obj_type} {schema}.{obj_name} TO {user};"
            else:
                # Schema level privilege
                grant_sql = f"GRANT {priv_type} ON SCHEMA {schema} TO {user};"

            # Execute SQL
            success = rs.execute_cmd(grant_sql)

            if success:
                # Add to privileges list
                self.privileges.append({
                    'schema_name': schema_name,
                    'object_name': object_name,
                    'object_type': object_type,
                    'privilege_type': privilege_type,
                    'is_grantable': False
                })

            return success
        except (ValueError, Exception) as e:
            record_error(rs, e)
            return False
    
    def revoke_privilege(self, schema_name: str, object_name: str, object_type: str,
                        privilege_type: str, rs: Redshift) -> bool:
        """
        Revoke a privilege from this user

        Args:
            schema_name: The name of the schema
            object_name: The name of the object
            object_type: The type of the object (TABLE, VIEW, FUNCTION, PROCEDURE)
            privilege_type: The type of privilege (SELECT, INSERT, UPDATE, DELETE, EXECUTE)
            rs: Redshift connection

        Returns:
            bool: True if successful, False otherwise
        """
        try:
            # Validate and sanitize identifiers
            assert_not_system_user(self.user_id, self.user_name)
            schema = validate_identifier(schema_name)
            obj_name = validate_identifier(object_name)
            obj_type = validate_object_type(object_type)
            priv_type = validate_privilege_type(privilege_type)
            user = validate_identifier(self.user_name)

            # Revoke privilege SQL
            if obj_type.upper() in ['TABLE', 'VIEW']:
                revoke_sql = f"REVOKE {priv_type} ON {schema}.{obj_name} FROM {user};"
            elif obj_type.upper() in ['FUNCTION', 'PROCEDURE']:
                revoke_sql = f"REVOKE EXECUTE ON {obj_type} {schema}.{obj_name} FROM {user};"
            else:
                # Schema level privilege
                revoke_sql = f"REVOKE {priv_type} ON SCHEMA {schema} FROM {user};"

            # Execute SQL
            success = rs.execute_cmd(revoke_sql)

            if success:
                # Remove from privileges list
                self.privileges = [p for p in self.privileges if not (
                    p['schema_name'] == schema_name and
                    p['object_name'] == object_name and
                    p['object_type'] == object_type and
                    p['privilege_type'] == privilege_type
                )]

            return success
        except (ValueError, Exception) as e:
            record_error(rs, e)
            return False
