"""Bulk + default privilege forms (milestone 5).

Used on both the user and role detail pages; the grantee is fixed to
the page's user/role via hidden fields and re-checked server-side.
Bulk grant/revoke and default-privilege changes are powerful, so both
forms carry an htmx confirmation dialog plus a server-side
confirm_action field.
"""
from fasthtml.common import *
from monsterui.all import *
from components.common import *

__all__ = ['mk_bulk_privileges', 'mk_default_privileges']

TABLE_PRIVS = ['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'REFERENCES', 'ALL']
SCHEMA_PRIVS = ['USAGE', 'CREATE']


def _privilege_options():
    # One select for both scopes; server validates privilege vs scope
    # and toasts the exact reason if the combination is invalid.
    privs = TABLE_PRIVS + [p for p in SCHEMA_PRIVS if p not in TABLE_PRIVS]
    return SelectOptions(privs)


def mk_bulk_privileges(grantee_type: str, grantee_name: str,
                       schemas: list):
    """Grant/revoke a whole schema or all tables in it."""
    return Div(
        H4('Bulk Privileges', cls='mb-4'),
        P('Grant or revoke on a whole schema, or on every table in it, '
          'in one statement.', cls=TextPresets.muted_sm),
        Form(
            Hidden(id='grantee_type', value=grantee_type),
            Hidden(id='grantee_name', value=grantee_name),
            Hidden(id='confirm_action', value='yes'),
            Grid(
                FormSectionDiv(
                    LabelSelect(*SelectOptions(schemas),
                                label='Schema', id='schema_name')),
                FormSectionDiv(
                    LabelSelect(
                        Option('All tables in schema', value='ALL_TABLES'),
                        Option('Whole schema', value='SCHEMA'),
                        label='Scope', id='scope')),
                FormSectionDiv(
                    LabelSelect(*_privilege_options(),
                                label='Privilege', id='privilege_type'),
                    HelpText('Schema scope: USAGE/CREATE/ALL. '
                             'Tables: SELECT/INSERT/UPDATE/DELETE/'
                             'REFERENCES/ALL.')),
                cols=3,
            ),
            DivFullySpaced(
                Button('Grant', id='btn-bulk-grant', name='action',
                       value='GRANT', cls=ButtonT.primary),
                Button('Revoke', id='btn-bulk-revoke', name='action',
                       value='REVOKE', cls=ButtonT.destructive),
            ),
            cls='space-y-6',
            hx_post='/privileges/bulk', hx_swap='none',
            hx_confirm=(f'Apply this bulk privilege change for '
                        f'{grantee_name}? It affects the whole schema '
                        f'or every table in it.'),
            hx_disabled_elt='#btn-bulk-grant, #btn-bulk-revoke',
        ),
    )


def mk_default_privileges(grantee_type: str, grantee_name: str,
                          schemas: list, current: list = None):
    """ALTER DEFAULT PRIVILEGES for future objects, + current list."""
    rows = []
    for d in (current or []):
        rows.append(Tr(
            Td(d.get('schema_name') or '-'),
            Td(d.get('owner_name') or '-'),
            Td(d.get('privilege_type') or '-'),
            Td('yes' if d.get('admin_option') else '-'),
        ))
    current_tbl = (
        Table(
            Thead(Tr(Th('Schema'), Th('Owner'), Th('Privilege'),
                     Th('Grantable'))),
            Tbody(*rows),
            cls=(TableT.striped, TableT.sm),
        ) if rows else P('No default privileges for this grantee yet.',
                         cls=TextPresets.muted_sm))

    return Div(
        H4('Default Privileges', cls='mb-4'),
        P('Privileges automatically granted on objects created later '
          'by the owner in the schema.', cls=TextPresets.muted_sm),
        current_tbl,
        Form(
            Hidden(id='grantee_type', value=grantee_type),
            Hidden(id='grantee_name', value=grantee_name),
            Hidden(id='confirm_action', value='yes'),
            Grid(
                FormSectionDiv(
                    LabelInput('Owner (user/role creating objects)',
                               id='owner_name'),
                    HelpText('Leave blank for the connected user.')),
                FormSectionDiv(
                    LabelSelect(
                        Option('User', value='USER'),
                        Option('Role', value='ROLE'),
                        label='Owner Type', id='owner_type')),
                FormSectionDiv(
                    LabelSelect(*SelectOptions(schemas),
                                label='Schema', id='schema_name')),
                cols=3,
            ),
            Grid(
                FormSectionDiv(
                    LabelSelect(
                        Option('Tables', value='TABLES'),
                        Option('Functions', value='FUNCTIONS'),
                        Option('Procedures', value='PROCEDURES'),
                        label='On', id='object_kind')),
                FormSectionDiv(
                    LabelSelect(*SelectOptions(TABLE_PRIVS + ['EXECUTE']),
                                label='Privilege', id='privilege_type'),
                    HelpText('Functions/procedures: EXECUTE or ALL.')),
                cols=3,
            ),
            DivFullySpaced(
                Button('Grant Default', id='btn-default-grant',
                       name='action', value='GRANT', cls=ButtonT.primary),
                Button('Revoke Default', id='btn-default-revoke',
                       name='action', value='REVOKE',
                       cls=ButtonT.destructive),
            ),
            cls='space-y-6',
            hx_post='/privileges/default', hx_swap='none',
            hx_confirm=(f'Apply this default-privilege change for '
                        f'{grantee_name}? It affects objects created '
                        f'in the future.'),
            hx_disabled_elt='#btn-default-grant, #btn-default-revoke',
        ),
    )
