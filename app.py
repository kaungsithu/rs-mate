import os

from fasthtml.common import *
from fasthtml.common import CheckboxX as fhCheckboxX
from redshift.database import Redshift
from redshift.user import RedshiftUser
from redshift.role import RedshiftRole
from redshift.group import RedshiftGroup
from redshift.privilege import (
    apply_bulk_privilege, apply_default_privileges,
    get_default_privileges, diff_privileges,
)
from redshift import catalog
from helpers.session_helper import *
from middleware import CSRF_JS, init_session, security_before
from monsterui.all import *
from components import *

# M6 admin shell: custom CSS/JS over MonsterUI (sidebar, cards,
# badges, skeletons, dark/light, '/' search shortcut). No list.js:
# search/pagination are server-side now.
from components.common import APP_CSS, APP_JS
hdrs = (Theme.violet.headers(mode='light'), Style(APP_CSS),
        Script(APP_JS), Script(CSRF_JS))
# Debug/live-reload are off by default; opt in for local development with
# RSMATE_DEBUG=1 (never enable on a shared/production deployment).
_debug = os.getenv('RSMATE_DEBUG', '').strip().lower() in ('1', 'true', 'yes')
# Session expiry + CSRF enforced before every route (middleware.py)
app, rt = fast_app(hdrs=hdrs, debug=_debug, live=_debug,
                   before=Beforeware(security_before))
setup_toasts(app)

# Helper function to store role in session
def set_role(session, role: RedshiftRole):
    sess_store_obj(session, 'rsrole', role)

# Helper function to get role from session
def get_role(session) -> RedshiftRole:
    return sess_get_obj(session, 'rsrole', RedshiftRole)


# ===== Shared route helpers (core-loop hardening) =====

def _selected(frm_data: dict, key: str):
    """Value of a select widget from form data.

    MonsterUI selects sometimes submit [first_option, chosen] and
    sometimes a plain string; the old code indexed [1] unconditionally,
    which silently took the second *character* of a plain string.
    """
    value = (frm_data or {}).get(key)
    if isinstance(value, list):
        chosen = [v for v in value if v]
        return chosen[-1] if chosen else None
    return value or None


def _error_detail(rs) -> str:
    """Actual failure reason recorded by the model layer, if any."""
    detail = getattr(rs, 'last_error', None)
    return f': {detail}' if detail else ''


def _toast_error(session, prefix: str, rs=None):
    add_toast(session, f'{prefix}{_error_detail(rs)}', 'error', True)


def _confirmed(frm_data: dict) -> bool:
    """Server-side confirmation for destructive/powerful actions.
    The UI also shows an htmx confirmation dialog; this field is what
    the server checks, so a bare POST cannot skip confirmation."""
    return (frm_data or {}).get('confirm_action') == 'yes'

# Home, DB info form
@rt('/')
def get(session):
    session.clear()
    init_session(session)
    return MainLayout(mk_db_frm(), nav_btns=False, session=session)

# Connect to Redshift, show Nav, User Table
@rt('/')
def post(session, rs: Redshift):
    session.clear()
    init_session(session)
    problems = rs.validation_problems()
    if problems:
        add_toast(session, ' '.join(problems), 'error', True)
        return RedirectResponse('/', status_code=303)

    if not rs.test_conn():
        # Surface the real reason (e.g. IAM: no AWS credentials in
        # this environment) instead of a generic failure.
        _toast_error(session, 'Could not connect to Redshift', rs)
        return RedirectResponse('/', status_code=303)

    set_rs(session, rs)
    session['active_btn'] = 'users'

    return RedirectResponse('/users', status_code=303)
    # return Div(
    #     mk_nav_bar(session),
    #     Div(mk_user_table(session), id='content-area'),
    # )


@rt('/user-groups/{user_id}')
def get(session, user_id: int):
    groups = RedshiftUser.get_user_groups(user_id, get_rs(session))
    return BadgeList(groups) if groups else '-'

# Get user roles for each user
@rt('/user-roles/{user_id}')
def get(session, user_id: int):
    roles = RedshiftUser.get_user_roles(user_id, get_rs(session))
    return BadgeList(roles) if roles else '-'



def _is_hx(request):
    return bool(request and request.headers.get('hx-request'))


@rt('/users')
def get(session, request=None, q: str = '', page: int = 1,
        per_page: int = 50):
    pg = catalog.users_page(get_rs(session), q, page, per_page)
    table = mk_user_table(pg.items, page=pg)
    if _is_hx(request):
        return table
    return MainLayout(table, active_btn='users', session=session)


# ===== User Groups =====
@rt('/user/add-group')
def post(session, frm_data: dict):
    user = get_user(session)
    group_name = _selected(frm_data, 'ugroup-select')
    if group_name: user.groups = set(user.groups) | set([group_name])
    set_user(session, user)
    ls_id = frm_data['group_list_id']
    return RemovableList(user.groups, id=ls_id, 
                         hx_post='/user/remove-group', hx_target=f'#{ls_id}')
    # return mk_user_groups(session, user)

@rt('/user/remove-group')
def post(session, frm_data: dict):
    user = get_user(session)
    user.groups = set(user.groups) - set(frm_data.keys())
    set_user(session, user)
    ls_id = frm_data['group_list_id']
    return RemovableList(user.groups, id=ls_id, 
                         hx_post='/user/remove-group', hx_target=f'#{ls_id}')
    # return mk_user_groups(session, user)

@rt('/user/save-groups')
def post(session, user: RedshiftUser):
    # Session user carries unsaved edits for every section; save only
    # groups, then merge the refreshed groups back without touching
    # roles/props edits (the old groups/roles overwrite TODO).
    user = get_user(session)
    rs = get_rs(session)
    if user.save_groups(rs):
        user.groups = RedshiftUser.get_user_groups(user.user_id, rs)
        set_user(session, user)
        add_toast(session, 'User groups saved successfully!', 'success', True)
    else:
        _toast_error(session, 'Error saving user groups', rs)
    return None

# ===== User Roles =====
@rt('/user/add-role')
def post(session, frm_data: dict):
    user = get_user(session)
    role_name = _selected(frm_data, 'urole-select')
    if role_name: user.roles = set(user.roles) | set([role_name])
    set_user(session, user)
    ls_id = frm_data['role_list_id']
    return RemovableList(user.roles, id=ls_id, 
                         hx_post='/user/remove-role', hx_target=f'#{ls_id}')

@rt('/user/remove-role')
def post(session, frm_data: dict):
    user = get_user(session)
    user.roles = set(user.roles) - set(frm_data.keys())
    set_user(session, user)
    ls_id = frm_data['role_list_id']
    return RemovableList(user.roles, id=ls_id, 
                         hx_post='/user/remove-role', hx_target=f'#{ls_id}')

@rt('/user/save-roles')
def post(session, user: RedshiftUser):
    user = get_user(session)
    rs = get_rs(session)
    if user.save_roles(rs):
        user.roles = RedshiftUser.get_user_roles(user.user_id, rs)
        set_user(session, user)
        add_toast(session, 'User roles saved successfully!', 'success', True)
    else:
        _toast_error(session, 'Error saving user roles', rs)
    return None

# Show user details
@rt('/user/{user_id}')
def get(session, user_id: int):
    try:
        rs = get_rs(session)
        user = RedshiftUser.get_user(user_id, rs)
        # Cached name/schema lists; schema relations load lazily
        # per tab (was: 4 queries x every schema into the session).
        all_groups = catalog.group_names(rs)
        all_roles = catalog.role_names(rs)
        schemas = catalog.schema_names(rs)
        if user:
            set_user(session, user)
            return MainLayout(mk_user_form(user, all_groups, all_roles, schemas, None, default_privileges=get_default_privileges(rs, user.user_name)), active_btn='users', session=session)
        else:
            add_toast(session, f'User with ID: {user_id} not found', 'error', True)
            return RedirectResponse('/users')
    except Exception:
        add_toast(session, f'Error retrieving user with ID: {user_id}', 'error', True)
        return RedirectResponse('/users')

@rt('/user/create')
def post(session, user: RedshiftUser):
    # Create the user in Redshift
    rs = get_rs(session)
    try:
        nu = RedshiftUser.create_user(user, rs=rs) # new user
        
        if nu:
            add_toast(session, f'User {user.user_name} created successfully!', 'success', True)
            # Redirect to the user detail page for further configuration
            return RedirectResponse(url=f'/user/{nu.user_id}', status_code=303)
        else:
            _toast_error(session, f'Error creating or unable to verify creating user {user.user_name}', rs)
            return RedirectResponse(url='/users', status_code=303)
    except Exception as e:
        add_toast(session, f'Error creating user: {str(e)}', 'error', True)
        return RedirectResponse(url='/users', status_code=303)

@rt('/user/save-props')
def post(session, user: RedshiftUser):
    rs = get_rs(session)
    if user.update(rs):
        # Merge saved props into the session user so groups/roles
        # edits in progress are preserved, not overwritten.
        sess_user = get_user(session)
        if sess_user and sess_user.user_id == user.user_id:
            for f in ('super_user', 'can_create_db', 'connection_limit',
                      'session_timeout', 'syslog_access',
                      'password_expiry'):
                setattr(sess_user, f, getattr(user, f))
            set_user(session, sess_user)
        add_toast(session, f'User: {user.user_name} saved successfully!', 'success', True)
    else:
        _toast_error(session, f'Error saving user: {user.user_name}', rs)
    return mk_user_props(user)

# Reset password (confirmation dialog + typed confirmation + match)
@rt('/user/reset-password')
def post(session, frm_data: dict):
    user = get_user(session)
    rs = get_rs(session)
    if not user:
        add_toast(session, 'No user selected!', 'error', True)
        return None
    if not _confirmed(frm_data):
        add_toast(session, 'Password reset not confirmed!', 'error', True)
        return None
    new_password = frm_data.get('new_password') or ''
    if new_password != (frm_data.get('confirm_password') or ''):
        add_toast(session, 'Passwords do not match!', 'error', True)
        return None
    if user.reset_password(new_password, rs):
        add_toast(session, f'Password reset for {user.user_name}!',
                  'success', True)
    else:
        _toast_error(session, f'Error resetting password for '
                              f'{user.user_name}', rs)
    return None

# ===== User Privileges =====
@rt('/user/load-table/{schema_name}')
def post(session, schema_name: str, frm_data: dict):
    # Get table name from form data
    table_name = _selected(frm_data, 'new-table-' + schema_name)
    if not table_name:
        return None
    
    # Check if the table already exists in the UI
    existing_table_id = f'table-row-{schema_name}-{table_name}'
    if frm_data.get(existing_table_id) == 'exists':
        # Table already exists in the UI, return a message
        return Div(
            P(f"Table '{table_name}' is already in the list.", cls="uk-text-warning"),
            cls="uk-margin-small"
        )
    
    # Create privilege checkboxes for the table
    return Tr(
                Td(table_name),
                Td(fhCheckboxX(id=f'priv-{schema_name}-{table_name}-SELECT', cls='uk-checkbox')),
                Td(fhCheckboxX(id=f'priv-{schema_name}-{table_name}-INSERT', cls='uk-checkbox')),
                Td(fhCheckboxX(id=f'priv-{schema_name}-{table_name}-UPDATE', cls='uk-checkbox')),
                Td(fhCheckboxX(id=f'priv-{schema_name}-{table_name}-DELETE', cls='uk-checkbox')),
                id=existing_table_id
            )

@rt('/user/load-view/{schema_name}')
def post(session, schema_name: str, frm_data: dict):
    # Get view name from form data
    view_name = _selected(frm_data, 'new-view-' + schema_name)
    if not view_name:
        return None
    
    # Check if the view already exists in the UI
    existing_view_id = f'view-row-{schema_name}-{view_name}'
    if frm_data.get(existing_view_id) == 'exists':
        # View already exists in the UI, return a message
        return Div(
            P(f"View '{view_name}' is already in the list.", cls="uk-text-warning"),
            cls="uk-margin-small"
        )
    
    # Create privilege checkboxes for the view
    return Tr(
                Td(view_name),
                Td(fhCheckboxX(id=f'priv-{schema_name}-{view_name}-SELECT', cls='uk-checkbox')),
                id=f'view-row-{schema_name}-{view_name}'
            )

@rt('/user/load-function/{schema_name}')
def post(session, schema_name: str, frm_data: dict):
    # Get function, procedure name from form data
    func = _selected(frm_data, 'new-func-' + schema_name)
    if not func:
        return None
    
    # Parse function type and name
    func_parts = func.split(':')
    if len(func_parts) != 2:
        return Div(
            P(f"Invalid function format: {func}", cls="uk-text-danger"),
            cls="uk-margin-small"
        )
    
    func_type = func_parts[0]
    func_name = func_parts[1]
    
    # Check if the function already exists in the UI
    existing_func_id = f'func-row-{schema_name}-{func_name}'
    if frm_data.get(existing_func_id) == 'exists':
        # Function already exists in the UI, return a message
        return Div(
            P(f"{func_type} '{func_name}' is already in the list.", cls="uk-text-warning"),
            cls="uk-margin-small"
        )
    
    # Create privilege checkboxes for the function
    return Tr(
                Td(func_type),
                Td(func_name),
                Td(fhCheckboxX(id=f'priv-{schema_name}-{func_name}-EXECUTE', cls='uk-checkbox')),
                id=existing_func_id
            )

@rt('/user/schema-content/{user_id}/{schema_name}')
def get(session, user_id: int, schema_name: str):
    try:
        rs = get_rs(session)
        user = get_user(session)
        if not user or user.user_id != user_id:
            user = RedshiftUser.get_user(user_id, rs)
        if not user:
            return Div(P('User not available'), cls='text-red-500')
        relations = {schema_name: catalog.schema_relations(rs, schema_name)}
        return get_user_schema_content(user, schema_name, relations)
    except Exception as e:
        return Div(P(f"Error loading schema content: {str(e)}"), cls='text-red-500')

# Delete user
@rt('/user/{user_id}')
def delete(session, user_id: int, confirm: str = ''):
    if confirm != 'delete':
        add_toast(session, 'User deletion not confirmed!', 'error', True)
        return None
    try:
        rs = get_rs(session)
        user = RedshiftUser.get_user(user_id, rs)
        
        if not user:
            add_toast(session, f'User with ID: {user_id} not found', 'error', True)
            return None
            
        # Delete user
        if user.delete(rs):
            add_toast(session, f'User {user.user_name} deleted successfully', 'success', True)
            return None
        else:
            _toast_error(session, f'Error deleting user {user.user_name}', rs)
            return None
    except Exception as e:
        add_toast(session, f'Error deleting user with ID {user_id}: {str(e)}', 'error', True)
        return None

@rt('/user/save-privileges')
def post(session, frm_data: dict):
    user = get_user(session)
    rs = get_rs(session)
    
    # Get current privileges from the database
    current_user = RedshiftUser.get_user(user.user_id, rs)
    current_privileges = current_user.privileges if current_user else []
    
    # Object types from cached one-schema relations (no per-object
    # queries); revocation scoped to schemas rendered in the form.
    loaded = frm_data.get('loaded_schema')
    loaded_schemas = ({loaded} if isinstance(loaded, str)
                      else set(loaded or [])) or None
    _lookups = {}
    def _object_type(schema_name, object_name, privilege_type):
        if schema_name not in _lookups:
            _lookups[schema_name] = catalog.object_type_lookup(
                rs, schema_name)
        found = _lookups[schema_name].get(object_name)
        if found:
            return found
        return 'FUNCTION' if privilege_type == 'EXECUTE' else 'TABLE'
    
    # Process form data to extract selected privileges
    selected_privileges = []
    for key, value in frm_data.items():
        if key.startswith('priv-') and (isinstance(value, list) and '1' in value):
            # Format: priv-{schema}-{object}-{privilege}
            parts = key.split('-')
            if len(parts) == 4:
                schema_name = parts[1]
                object_name = parts[2]
                privilege_type = parts[3]
                
                # Determine object type based on database metadata
                object_type = _object_type(schema_name, object_name, privilege_type)
                
                selected_privileges.append({
                    'schema_name': schema_name,
                    'object_name': object_name,
                    'object_type': object_type,
                    'privilege_type': privilege_type
                })
    
    privileges_to_grant, privileges_to_revoke = diff_privileges(
        current_privileges, selected_privileges, loaded_schemas)
    
    # Apply changes
    success = True
    revoked_count = 0
    granted_count = 0
    errors = []
    
    # Revoke privileges
    for privilege in privileges_to_revoke:
        if user.revoke_privilege(
            privilege['schema_name'],
            privilege['object_name'],
            privilege['object_type'],
            privilege['privilege_type'],
            rs
        ):
            revoked_count += 1
        else:
            success = False
            if getattr(rs, 'last_error', None):
                errors.append(rs.last_error)
    
    # Grant privileges
    for privilege in privileges_to_grant:
        if user.grant_privilege(
            privilege['schema_name'],
            privilege['object_name'],
            privilege['object_type'],
            privilege['privilege_type'],
            rs
        ):
            granted_count += 1
        else:
            success = False
            if getattr(rs, 'last_error', None):
                errors.append(rs.last_error)
    
    # Refresh user privileges
    updated_user = RedshiftUser.get_user(user.user_id, rs)
    if updated_user:
        set_user(session, updated_user)
    
    # Show appropriate message
    if success:
        if granted_count > 0 and revoked_count > 0:
            add_toast(session, f'Privileges updated successfully! Granted: {granted_count}, Revoked: {revoked_count}', 'success', True)
        elif granted_count > 0:
            add_toast(session, f'Privileges granted successfully! Count: {granted_count}', 'success', True)
        elif revoked_count > 0:
            add_toast(session, f'Privileges revoked successfully! Count: {revoked_count}', 'success', True)
        else:
            add_toast(session, 'No privilege changes were needed.', 'info', True)
    else:
        detail = f" First error: {errors[0]}" if errors else ''
        if granted_count > 0 or revoked_count > 0:
            add_toast(session, f'Some privileges updated, but errors occurred. Granted: {granted_count}, Revoked: {revoked_count}.{detail}', 'warning', True)
        else:
            add_toast(session, f'Error updating privileges!{detail}', 'error', True)
    
    return None

# ===== Roles =====
@rt('/roles')
def get(session, request=None, q: str = '', page: int = 1,
        per_page: int = 50):
    pg = catalog.roles_page(get_rs(session), q, page, per_page)
    table = mk_role_table(pg.items, page=pg)
    if _is_hx(request):
        return table
    return MainLayout(table, active_btn='roles', session=session)

# Get role users for each role
@rt('/role-users/{role_name}')
def get(session, role_name: str):
    users = RedshiftRole.get_role_users(role_name, get_rs(session))
    return BadgeList(users) if users else '-'

# Get nested roles for each role
@rt('/role-nested-roles/{role_name}')
def get(session, role_name: str):
    nested_roles = RedshiftRole.get_role_nested_roles(role_name, get_rs(session))
    return BadgeList(nested_roles) if nested_roles else '-'

# Show role details
@rt('/role/{role_name}')
def get(session, role_name: str):
    try:
        rs = get_rs(session)
        role = RedshiftRole.get_role(role_name, rs)
        all_roles = catalog.role_names(rs)
        schemas = catalog.schema_names(rs)
        if role:
            set_role(session, role)
            return MainLayout(mk_role_form(role, all_roles, schemas, None, default_privileges=get_default_privileges(rs, role.role_name)), active_btn='roles', session=session)
        else:
            add_toast(session, f'Role with name: {role_name} not found', 'error', True)
            return RedirectResponse('/roles')
    except Exception as e:
        add_toast(session, f'Error retrieving role with name: {role_name}: {str(e)}', 'error', True)
        return RedirectResponse('/roles')

# Delete role
@rt('/role/{role_name}')
def delete(session, role_name: str, confirm: str = ''):
    if confirm != 'delete':
        add_toast(session, 'Role deletion not confirmed!', 'error', True)
        return None
    try:
        rs = get_rs(session)
        role = RedshiftRole.get_role(role_name, rs)
        
        if not role:
            add_toast(session, f'Role with name: {role_name} not found', 'error', True)
            return None
            
        # Check if role has users
        if role.users:
            add_toast(session, f'Cannot delete role {role_name} because it is granted to users', 'error', True)
            return None
            
        # Delete role
        if role.delete(rs):
            add_toast(session, f'Role {role_name} deleted successfully', 'success', True)
            return None
        else:
            _toast_error(session, f'Error deleting role {role_name}', rs)
            return None
    except Exception as e:
        add_toast(session, f'Error deleting role {role_name}: {str(e)}', 'error', True)
        return None

# Create role
@rt('/role/create')
def post(session, frm_data: dict):
    role_name = frm_data.get('role_name')
    
    if not role_name:
        add_toast(session, 'Role name is required!', 'error', True)
        return RedirectResponse('/roles', status_code=303)
    
    # Create the role in Redshift
    rs = get_rs(session)
    try:
        role = RedshiftRole.create_role(role_name, rs)
        
        if role:
            add_toast(session, f'Role {role_name} created successfully!', 'success', True)
            # Redirect to the role detail page for further configuration
            return RedirectResponse(url=f'/role/{role.role_name}', status_code=303)
        else:
            _toast_error(session, f'Error creating role {role_name}', rs)
            return RedirectResponse(url='/roles', status_code=303)
    except Exception as e:
        add_toast(session, f'Error creating role: {str(e)}', 'error', True)
        return RedirectResponse(url='/roles', status_code=303)

# ===== Role Nested Roles =====
@rt('/role/add-nested-role')
def post(session, frm_data: dict):
    role = get_role(session)
    nested_role_name = _selected(frm_data, 'nested-role-select')
    if nested_role_name: role.nested_roles = set(role.nested_roles) | set([nested_role_name])
    set_role(session, role)
    ls_id = frm_data['nested_role_list_id']
    return RemovableList(role.nested_roles, id=ls_id, 
                         hx_post='/role/remove-nested-role', hx_target=f'#{ls_id}')

@rt('/role/remove-nested-role')
def post(session, frm_data: dict):
    role = get_role(session)
    role.nested_roles = set(role.nested_roles) - set(frm_data.keys())
    set_role(session, role)
    ls_id = frm_data['nested_role_list_id']
    return RemovableList(role.nested_roles, id=ls_id, 
                         hx_post='/role/remove-nested-role', hx_target=f'#{ls_id}')

@rt('/role/save-nested-roles')
def post(session, role: RedshiftRole):
    role = get_role(session)
    rs = get_rs(session)
    if role.update_nested_roles(role.nested_roles, rs):
        role.nested_roles = set(
            RedshiftRole.get_role_nested_roles(role.role_name, rs))
        set_role(session, role)
        add_toast(session, 'Nested roles saved successfully!', 'success', True)
    else:
        _toast_error(session, 'Error saving nested roles', rs)
    return None

# ===== Role Privileges =====
@rt('/role/get-schema-tables/{schema_name}')
def get(session, schema_name: str):
    rs = get_rs(session)
    
    # Get tables for the schema
    tables = rs.get_schema_tables(schema_name)
    
    # Return options for select
    options = SelectOptions(tables)
    return ''.join([str(option) for option in options])

@rt('/role/get-schema-views/{schema_name}')
def get(session, schema_name: str):
    rs = get_rs(session)
    
    # Get views for the schema
    views = rs.get_schema_views(schema_name)
    
    # Return options for select
    options = SelectOptions(views)
    return ''.join([str(option) for option in options])

@rt('/role/get-schema-functions/{schema_name}')
def get(session, schema_name: str, frm_data: dict):
    rs = get_rs(session)
    func_type = frm_data.get('new-func-type-' + schema_name)
    
    if func_type == 'FUNCTION':
        # Get functions for the schema
        funcs = rs.get_schema_functions(schema_name)
    else:
        # Get procedures for the schema
        funcs = rs.get_schema_procedures(schema_name)
    
    # Return options for select
    options = SelectOptions(funcs)
    return ''.join([str(option) for option in options])


@rt('/role/load-table/{schema_name}')
def post(session, schema_name: str, frm_data: dict):
    # Get table name from form data
    table_name = _selected(frm_data, 'new-table-' + schema_name)
    if not table_name:
        return None
    
    # Check if the table already exists in the UI
    existing_table_id = f'table-row-{schema_name}-{table_name}'
    if frm_data.get(existing_table_id) == 'exists':
        # Table already exists in the UI, return a message
        return Div(
            P(f"Table '{table_name}' is already in the list.", cls="uk-text-warning"),
            cls="uk-margin-small"
        )
    
    # Create privilege checkboxes for the table
    return Tr(
                Td(table_name),
                Td(fhCheckboxX(id=f'priv-{schema_name}-{table_name}-SELECT', cls='uk-checkbox')),
                Td(fhCheckboxX(id=f'priv-{schema_name}-{table_name}-INSERT', cls='uk-checkbox')),
                Td(fhCheckboxX(id=f'priv-{schema_name}-{table_name}-UPDATE', cls='uk-checkbox')),
                Td(fhCheckboxX(id=f'priv-{schema_name}-{table_name}-DELETE', cls='uk-checkbox')),
                id=existing_table_id
            )

@rt('/role/load-view/{schema_name}')
def post(session, schema_name: str, frm_data: dict):
    # Get view name from form data
    view_name = _selected(frm_data, 'new-view-' + schema_name)
    if not view_name:
        return None
    
    # Check if the view already exists in the UI
    existing_view_id = f'view-row-{schema_name}-{view_name}'
    if frm_data.get(existing_view_id) == 'exists':
        # View already exists in the UI, return a message
        return Div(
            P(f"View '{view_name}' is already in the list.", cls="uk-text-warning"),
            cls="uk-margin-small"
        )
    
    # Create privilege checkboxes for the view
    return Tr(
                Td(view_name),
                Td(fhCheckboxX(id=f'priv-{schema_name}-{view_name}-SELECT', cls='uk-checkbox')),
                Td(fhCheckboxX(id=f'priv-{schema_name}-{view_name}-INSERT', cls='uk-checkbox')),
                Td(fhCheckboxX(id=f'priv-{schema_name}-{view_name}-UPDATE', cls='uk-checkbox')),
                Td(fhCheckboxX(id=f'priv-{schema_name}-{view_name}-DELETE', cls='uk-checkbox')),
                id=existing_view_id
            )

@rt('/role/load-function/{schema_name}')
def get(session, schema_name: str, frm_data: dict):
    # Get function, procedure name from form data
    func = _selected(frm_data, 'new-func-' + schema_name)
    if not func:
        return None
    
    # Parse function type and name
    func_parts = func.split(':')
    if len(func_parts) != 2:
        return Div(
            P(f"Invalid function format: {func}", cls="uk-text-danger"),
            cls="uk-margin-small"
        )
    
    func_type = func_parts[0]
    func_name = func_parts[1]
    
    # Check if the function already exists in the UI
    existing_func_id = f'func-row-{schema_name}-{func_name}'
    if frm_data.get(existing_func_id) == 'exists':
        # Function already exists in the UI, return a message
        return Div(
            P(f"{func_type} '{func_name}' is already in the list.", cls="uk-text-warning"),
            cls="uk-margin-small"
        )
    
    # Create privilege checkboxes for the function
    return Tr(
                Td(func_type),
                Td(func_name),
                Td(fhCheckboxX(id=f'priv-{schema_name}-{func_name}-EXECUTE', cls='uk-checkbox')),
                id=existing_func_id
            )

@rt('/role/save-privileges')
def post(session, frm_data: dict):
    role = get_role(session)
    rs = get_rs(session)
    
    # Get current privileges from the database
    current_role = RedshiftRole.get_role(role.role_name, rs)
    current_privileges = current_role.privileges if current_role else []
    
    # Object types from cached one-schema relations (no per-object
    # queries); revocation scoped to schemas rendered in the form.
    loaded = frm_data.get('loaded_schema')
    loaded_schemas = ({loaded} if isinstance(loaded, str)
                      else set(loaded or [])) or None
    _lookups = {}
    def _object_type(schema_name, object_name, privilege_type):
        if schema_name not in _lookups:
            _lookups[schema_name] = catalog.object_type_lookup(
                rs, schema_name)
        found = _lookups[schema_name].get(object_name)
        if found:
            return found
        return 'FUNCTION' if privilege_type == 'EXECUTE' else 'TABLE'
    
    # Process form data to extract selected privileges
    selected_privileges = []
    for key, value in frm_data.items():
        if key.startswith('priv-') and (isinstance(value, list) and '1' in value):
            # Format: priv-{schema}-{object}-{privilege}
            parts = key.split('-')
            if len(parts) == 4:
                schema_name = parts[1]
                object_name = parts[2]
                privilege_type = parts[3]
                
                # Determine object type based on database metadata
                object_type = _object_type(schema_name, object_name, privilege_type)
                
                selected_privileges.append({
                    'schema_name': schema_name,
                    'object_name': object_name,
                    'object_type': object_type,
                    'privilege_type': privilege_type
                })
    
    privileges_to_grant, privileges_to_revoke = diff_privileges(
        current_privileges, selected_privileges, loaded_schemas)
    
    # Apply changes
    success = True
    revoked_count = 0
    granted_count = 0
    errors = []
    
    # Revoke privileges
    for privilege in privileges_to_revoke:
        if role.revoke_privilege(
            privilege['schema_name'],
            privilege['object_name'],
            privilege['object_type'],
            privilege['privilege_type'],
            rs
        ):
            revoked_count += 1
        else:
            success = False
            if getattr(rs, 'last_error', None):
                errors.append(rs.last_error)
    
    # Grant privileges
    for privilege in privileges_to_grant:
        if role.grant_privilege(
            privilege['schema_name'],
            privilege['object_name'],
            privilege['object_type'],
            privilege['privilege_type'],
            rs
        ):
            granted_count += 1
        else:
            success = False
            if getattr(rs, 'last_error', None):
                errors.append(rs.last_error)
    
    # Refresh role privileges
    updated_role = RedshiftRole.get_role(role.role_name, rs)
    if updated_role:
        set_role(session, updated_role)
    
    # Show appropriate message
    if success:
        if granted_count > 0 and revoked_count > 0:
            add_toast(session, f'Privileges updated successfully! Granted: {granted_count}, Revoked: {revoked_count}', 'success', True)
        elif granted_count > 0:
            add_toast(session, f'Privileges granted successfully! Count: {granted_count}', 'success', True)
        elif revoked_count > 0:
            add_toast(session, f'Privileges revoked successfully! Count: {revoked_count}', 'success', True)
        else:
            add_toast(session, 'No privilege changes were needed.', 'info', True)
    else:
        detail = f" First error: {errors[0]}" if errors else ''
        if granted_count > 0 or revoked_count > 0:
            add_toast(session, f'Some privileges updated, but errors occurred. Granted: {granted_count}, Revoked: {revoked_count}.{detail}', 'warning', True)
        else:
            add_toast(session, f'Error updating privileges!{detail}', 'error', True)
    
    return None

# ===== Role Schema Content =====
@rt('/role/schema-nav/{schema_name}')
def get(session, schema_name: str):
    return mk_schema_nav('', catalog.schema_names(get_rs(session)),
                         schema_name)

@rt('/role/schema-content/{role_name}/{schema_name}')
def get(session, role_name: str, schema_name: str):
    try:
        rs = get_rs(session)
        role = get_role(session)
        if not role or role.role_name != role_name:
            role = RedshiftRole.get_role(role_name, rs)
        if not role:
            return Div(P('Role not available'), cls='text-red-500')
        relations = {schema_name: catalog.schema_relations(rs, schema_name)}
        schemas = catalog.schema_names(rs)
        return (get_schema_content(role, schema_name, relations),
                mk_schema_nav(role_name, schemas, schema_name))
    except Exception as e:
        return Div(P(f"Error loading schema content: {str(e)}"), cls='text-red-500')

# ===== Groups =====
@rt('/groups')
def get(session, request=None, q: str = '', page: int = 1,
        per_page: int = 50):
    pg = catalog.groups_page(get_rs(session), q, page, per_page)
    table = mk_group_table(pg.items, page=pg)
    if _is_hx(request):
        return table
    return MainLayout(table, active_btn='groups', session=session)


# ===== Picker option search (server-side, capped, cached names) =====

@rt('/options/{kind}')
def get(session, kind: str, q: str = ''):
    rs = get_rs(session)
    names = {'users': catalog.user_names, 'roles': catalog.role_names,
             'groups': catalog.group_names,
             'schemas': catalog.schema_names}.get(kind)
    if names is None:
        return ''
    hits, _total = catalog.search_names(names(rs), q, limit=50)
    return ''.join(str(o) for o in SelectOptions(hits))


@rt('/objects/{schema_name}/{kind}')
def get(session, schema_name: str, kind: str, q: str = ''):
    rs = get_rs(session)
    rel = catalog.schema_relations(rs, schema_name, search=q, limit=50)
    if kind == 'functions':
        items = ([f'FUNCTION:{f}' for f in rel['functions']] +
                 [f'PROCEDURE:{f}' for f in rel['procedures']])
        labels = rel['functions'] + rel['procedures']
        return ''.join(str(o) for o in SelectOptions(labels, items))
    items = rel.get(kind, [])
    return ''.join(str(o) for o in SelectOptions(items))

# Get group users for each group
@rt('/group-users/{group_name}')
def get(session, group_name: str):
    users = RedshiftGroup.get_group_users(group_name, get_rs(session))
    return BadgeList(users) if users else '-'

# Show group details
@rt('/group/{group_name}')
def get(session, group_name: str):
    try:
        rs = get_rs(session)
        group = RedshiftGroup.get_group(group_name, rs)
        all_users = catalog.user_names(rs)
        
        if group:
            set_group(session, group)
            return MainLayout(mk_group_form(group, all_users), active_btn='groups', session=session)
        else:
            add_toast(session, f'Group with name: {group_name} not found', 'error', True)
            return RedirectResponse('/groups')
    except Exception as e:
        add_toast(session, f'Error retrieving group with name: {group_name}: {str(e)}', 'error', True)
        return RedirectResponse('/groups')

# Delete group
@rt('/group/{group_name}')
def delete(session, group_name: str, confirm: str = ''):
    if confirm != 'delete':
        add_toast(session, 'Group deletion not confirmed!', 'error', True)
        return None
    try:
        rs = get_rs(session)
        group = RedshiftGroup.get_group(group_name, rs)
        
        if not group:
            add_toast(session, f'Group with name: {group_name} not found', 'error', True)
            return None
            
        # Delete group
        if group.delete(rs):
            add_toast(session, f'Group {group_name} deleted successfully', 'success', True)
            return None
        else:
            _toast_error(session, f'Error deleting group {group_name}', rs)
            return None
    except Exception as e:
        add_toast(session, f'Error deleting group {group_name}: {str(e)}', 'error', True)
        return None

# Create group
@rt('/group/create')
def post(session, frm_data: dict):
    group_name = frm_data.get('group_name')
    
    if not group_name:
        add_toast(session, 'Group name is required!', 'error', True)
        return RedirectResponse('/groups', status_code=303)
    
    # Create the group in Redshift
    rs = get_rs(session)
    try:
        group = RedshiftGroup.create_group(group_name, rs)
        
        if group:
            add_toast(session, f'Group {group_name} created successfully!', 'success', True)
            # Redirect to the group detail page for further configuration
            return RedirectResponse(url=f'/group/{group.group_name}', status_code=303)
        else:
            _toast_error(session, f'Error creating group {group_name}', rs)
            return RedirectResponse(url='/groups', status_code=303)
    except Exception as e:
        add_toast(session, f'Error creating group: {str(e)}', 'error', True)
        return RedirectResponse(url='/groups', status_code=303)

# ===== Group Users =====
@rt('/group/add-user')
def post(session, frm_data: dict):
    group = get_group(session)
    user_name = _selected(frm_data, 'user-select')
    if user_name: group.users = set(group.users) | set([user_name])
    set_group(session, group)
    ls_id = frm_data['user_list_id']
    return RemovableList(group.users, id=ls_id, 
                         hx_post='/group/remove-user', hx_target=f'#{ls_id}')

@rt('/group/remove-user')
def post(session, frm_data: dict):
    group = get_group(session)
    group.users = set(group.users) - set(frm_data.keys())
    set_group(session, group)
    ls_id = frm_data['user_list_id']
    return RemovableList(group.users, id=ls_id, 
                         hx_post='/group/remove-user', hx_target=f'#{ls_id}')

@rt('/group/save-users')
def post(session, group: RedshiftGroup):
    group = get_group(session)
    rs = get_rs(session)
    if group.update_users(group.users, rs):
        group.users = set(RedshiftGroup.get_group_users(group.group_name, rs))
        set_group(session, group)
        add_toast(session, 'Group users saved successfully!', 'success', True)
    else:
        _toast_error(session, 'Error saving group users', rs)
    return None


# ===== Bulk & Default Privileges =====

def _grantee_matches_session(session, frm_data):
    """Bulk/default forms are fixed to the detail page's user/role;
    refuse if the posted grantee is not the session's user/role."""
    gtype = (frm_data.get('grantee_type') or '').upper()
    gname = frm_data.get('grantee_name') or ''
    if gtype == 'USER':
        user = get_user(session)
        return bool(user and user.user_name == gname)
    if gtype == 'ROLE':
        role = get_role(session)
        return bool(role and role.role_name == gname)
    return False


@rt('/privileges/bulk')
def post(session, frm_data: dict):
    rs = get_rs(session)
    if not _confirmed(frm_data):
        add_toast(session, 'Bulk privilege change not confirmed!',
                  'error', True)
        return None
    if not _grantee_matches_session(session, frm_data):
        add_toast(session, 'Grantee does not match the open user/role!',
                  'error', True)
        return None
    action = (frm_data.get('action') or '').upper()
    ok = apply_bulk_privilege(
        rs, action, frm_data.get('privilege_type') or '',
        frm_data.get('scope') or '', _selected(frm_data, 'schema_name') or '',
        frm_data.get('grantee_type') or '',
        frm_data.get('grantee_name') or '')
    if ok:
        add_toast(session, f"Bulk {action} applied for "
                           f"{frm_data.get('grantee_name')}!", 'success', True)
    else:
        _toast_error(session, f'Error applying bulk {action}', rs)
    return None


@rt('/privileges/default')
def post(session, frm_data: dict):
    rs = get_rs(session)
    if not _confirmed(frm_data):
        add_toast(session, 'Default privilege change not confirmed!',
                  'error', True)
        return None
    if not _grantee_matches_session(session, frm_data):
        add_toast(session, 'Grantee does not match the open user/role!',
                  'error', True)
        return None
    action = (frm_data.get('action') or '').upper()
    ok = apply_default_privileges(
        rs, action, frm_data.get('privilege_type') or '',
        _selected(frm_data, 'schema_name') or '',
        frm_data.get('grantee_type') or '',
        frm_data.get('grantee_name') or '',
        owner_type=frm_data.get('owner_type') or 'USER',
        owner_name=(frm_data.get('owner_name') or '').strip() or None,
        object_kind=frm_data.get('object_kind') or 'TABLES')
    if ok:
        add_toast(session, f"Default privileges {action} applied for "
                           f"{frm_data.get('grantee_name')}! Reload to "
                           f"see the updated list.", 'success', True)
    else:
        _toast_error(session, f'Error applying default privileges '
                              f'{action}', rs)
    return None

# ===== End Routes =====

if __name__ == '__main__':
    try:
        serve(reload=_debug)
    except KeyboardInterrupt:
        pass
    finally:
        sys.exit(0)
