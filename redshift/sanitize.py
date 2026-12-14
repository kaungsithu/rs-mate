"""
SQL sanitization utilities for preventing SQL injection in DDL/DCL statements.

Since Redshift DDL/DCL statements do not support parameterized identifiers,
we use strict allowlist validation and literal escaping instead.
"""

import re


# Strict regex for valid SQL identifiers: [a-zA-Z_][a-zA-Z0-9_]{0,126}
VALID_IDENTIFIER_PATTERN = re.compile(r'^[a-zA-Z_][a-zA-Z0-9_]{0,126}$')


def validate_identifier(name: str) -> str:
    """
    Validate a SQL identifier (username, role, group, schema, table, etc.)
    against a strict allowlist regex.

    Args:
        name: The identifier to validate

    Returns:
        The validated identifier (unchanged if valid)

    Raises:
        ValueError: If the identifier is invalid
    """
    if not isinstance(name, str):
        raise ValueError(f"Identifier must be a string, got {type(name).__name__}")

    if not name:
        raise ValueError("Identifier cannot be empty")

    if not VALID_IDENTIFIER_PATTERN.match(name):
        raise ValueError(
            f"Invalid identifier '{name}': must start with a letter or underscore, "
            f"contain only alphanumerics and underscores, and be at most 127 characters"
        )

    return name


def escape_literal(value: str) -> str:
    """
    Escape a string literal for SQL by doubling single quotes and wrapping in quotes.

    This prevents SQL injection in string literals.

    Args:
        value: The string value to escape

    Returns:
        The escaped and quoted string literal (e.g., 'value with ''quotes''')

    Raises:
        ValueError: If the value contains null bytes
    """
    if not isinstance(value, str):
        raise ValueError(f"Literal must be a string, got {type(value).__name__}")

    if '\0' in value:
        raise ValueError("String literals cannot contain null bytes")

    # Double single quotes and wrap in single quotes
    escaped = value.replace("'", "''")
    return f"'{escaped}'"


def validate_int(value, field: str, minimum: int = 0,
                 maximum: int = 2**31 - 1) -> int:
    """Validate an integer that will be interpolated into DDL.

    Form data arrives as strings, so accept digit strings; reject bools,
    floats with fractions, and anything with non-digit characters (the
    injection vector for e.g. CONNECTION LIMIT / SESSION TIMEOUT).
    """
    if isinstance(value, bool):
        raise ValueError(f"{field} must be an integer")
    if isinstance(value, str):
        value = value.strip()
        if not re.fullmatch(r'-?\d+', value):
            raise ValueError(f"{field} must be an integer, got {value!r}")
        value = int(value)
    if not isinstance(value, int):
        raise ValueError(f"{field} must be an integer, got {type(value).__name__}")
    if not minimum <= value <= maximum:
        raise ValueError(f"{field} must be between {minimum} and {maximum}")
    return value


def validate_choice(value: str, allowed, field: str) -> str:
    """Validate a keyword interpolated into DDL against an allowlist.

    Returns the canonical (upper-case) keyword.
    """
    if not isinstance(value, str) or value.strip().upper() not in allowed:
        raise ValueError(
            f"Invalid {field} {value!r}: must be one of {sorted(allowed)}")
    return value.strip().upper()


# Keywords that may appear in GRANT/REVOKE ... ON <object_type> ...
OBJECT_TYPES = {'TABLE', 'VIEW', 'FUNCTION', 'PROCEDURE', 'SCHEMA'}

# Privilege keywords RSMate may grant/revoke (Redshift table/schema/
# function privileges). Anything else is rejected before SQL is built.
PRIVILEGE_TYPES = {
    'SELECT', 'INSERT', 'UPDATE', 'DELETE', 'REFERENCES', 'EXECUTE',
    'CREATE', 'USAGE', 'TEMPORARY', 'ALL',
}

SYSLOG_ACCESS_TYPES = {'RESTRICTED', 'UNRESTRICTED'}


def validate_object_type(value: str) -> str:
    return validate_choice(value, OBJECT_TYPES, 'object_type')


def validate_privilege_type(value: str) -> str:
    return validate_choice(value, PRIVILEGE_TYPES, 'privilege_type')


def validate_syslog_access(value: str) -> str:
    return validate_choice(value, SYSLOG_ACCESS_TYPES, 'syslog_access')


# --- System user/role guards (server-side, not just hidden in the UI) ---
# Redshift reserves low user IDs for system users (the UI already treats
# id <= 100 as system); rdsdb/awsuser are the well-known internal names.
SYSTEM_USER_MAX_ID = 100
SYSTEM_USER_NAMES = {'rdsdb', 'awsuser'}


def is_system_user(user_id=None, user_name: str = None) -> bool:
    if user_name and user_name.strip().lower() in SYSTEM_USER_NAMES:
        return True
    try:
        return user_id is not None and int(user_id) <= SYSTEM_USER_MAX_ID
    except (TypeError, ValueError):
        return False


def assert_not_system_user(user_id=None, user_name: str = None) -> None:
    if is_system_user(user_id, user_name):
        raise ValueError(
            f"Refusing to modify system user {user_name or user_id!r} "
            f"(id <= {SYSTEM_USER_MAX_ID} or reserved name)")


def is_system_role(role_name: str = None) -> bool:
    """Redshift system-defined roles are sys:-prefixed (e.g. sys:monitor)."""
    return bool(role_name) and role_name.strip().lower().startswith('sys:')


def assert_not_system_role(role_name: str = None) -> None:
    if is_system_role(role_name):
        raise ValueError(f"Refusing to modify system role {role_name!r}")
