from fasthtml.common import *
from monsterui.all import *
from redshift.group import RedshiftGroup
from helpers.session_helper import *
from components.common import *

__all__ = [
    'mk_delete_group_modal', 'mk_group_link', 'mk_group_table', 'mk_group_users', 'mk_group_form'
]

# ===== Group list table =====

def mk_delete_group_modal(group_name):
    """Create a delete confirmation modal for a group"""
    delete_btn_id = f'delete-btn-{group_name}'
    return Modal(
        ModalHeader(H3(f"Delete Group: {group_name}")),
        ModalBody(
            P(f"Are you sure you want to delete group {group_name}?", cls=TextPresets.muted_lg),
            DivFullySpaced(
                Button("Cancel", cls=ButtonT.ghost, data_uk_toggle=f"target: #delete-group-modal-{group_name}"),
                DivLAligned(
                    Button("Delete", id=delete_btn_id, cls=ButtonT.destructive, 
                           hx_delete=f'/group/{group_name}?confirm=delete',
                           hx_target=f'#group-row-{group_name}',
                           hx_swap='outerHTML',
                           hx_disabled_elt=f'#{delete_btn_id}',
                           data_uk_toggle=f"target: #delete-group-modal-{group_name}"),
                    Loading((LoadingT.bars, LoadingT.sm, 'ml-2'), htmx_indicator=True)
                )
            )
        ),
        id=f'delete-group-modal-{group_name}'
    )

def mk_group_link(group: RedshiftGroup):
    return A(group.group_name, href=f'/group/{group.group_name}', cls='text-blue-500')

def mk_group_table(groups=None, page=None):
    groups = groups or []
    rows = []
    for group in groups:
        rows.append(Tr(
            Td(mk_group_link(group), cls='GroupName'),
            Td(BadgeList(sorted(getattr(group, 'users', []) or [])),
               cls='Users'),
            Td(DeleteButton(f'/group/{group.group_name}?confirm=delete',
                            f'group-row-{group.group_name}',
                            group.group_name), cls='Actions'),
            id=f'group-row-{group.group_name}'))
    tbl = Table(Thead(Tr(*map(Th, ['Group Name', 'Users', 'Actions']))),
                Tbody(*rows), cls='rs-table')
    if not groups:
        tbl = Div(P('No groups match. Try a different search.',
                    cls=TextPresets.muted_lg), cls='py-8 text-center')
    ctrls = DivFullySpaced(
        SearchBar('/groups', page.search if page else '',
                  'Search groups…  ( / )',
                  per_page=page.per_page if page else 50),
        Button(UkIcon('plus'), 'Add Group', cls=ButtonT.primary,
               data_uk_toggle="target: #new-group-modal"))
    new_group_modal = Modal(
        ModalHeader(H3("Create New Group")),
        ModalBody(Form(
            FormSectionDiv(
                LabelInput('Group Name', id='group_name', required=True),
                HelpText('Redshift group name (required)')),
            DividerSplit(cls='my-4'),
            DivFullySpaced(
                Button("Cancel", cls=ButtonT.default,
                       data_uk_toggle="target: #new-group-modal"),
                Button('Create Group', id='btn-create-group',
                       cls=ButtonT.primary,
                       data_uk_toggle="target: #new-group-modal"),
                Loading((LoadingT.bars, LoadingT.lg, 'mx-4'),
                        htmx_indicator=True)),
            cls='space-y-6', action='/group/create', method='post',
            hx_disabled_elt='#btn-create-group')),
        id='new-group-modal')
    header = (H4('Redshift Groups'),
              Subtitle('Click a group name to manage members'))
    card = Card((ctrls, SkeletonRows(), tbl,
                 PageControls(page, '/groups') if page else ''),
                header=header, id='groups-table', cls='w-full mb-6')
    return Div(card, new_group_modal, id='list-area')


# ===== Group Management =====

# === Group Users ===
def mk_group_users(group: RedshiftGroup, all_users: list):
    group_users_frm = Form(
                DivFullySpaced(
                    H4('Users'), 
                    Loading((LoadingT.bars, LoadingT.lg, 'mx-4'), htmx_indicator=True),
                    DivRAligned(
                        Button('Save Users', id='btn-save-users', cls=ButtonT.primary),
                        cls='space-x-2'
                    ),
                    cls='space-y-2'
                ),
                Div(
                    Hidden(id='group_name', value=group.group_name),
                    Hidden(id='user_list_id', value='user-list'),
                    ListAddRemove(*SelectOptions(list(all_users)[:50]), 
                                  items=group.users, placeholder='Select User', 
                                  id='user-select', ls_id='user-list', 
                                  add_hx_post='/group/add-user', remove_hx_post='/group/remove-user',
                                  search_url='/options/users'),
                    cls='space-y-4', 
                ),
                id='group-users-form',
                hx_post='/group/save-users', hx_swap='none',
                hx_disabled_elt='#btn-save-users'
            )
    return fill_form(group_users_frm, group)

# ===== Main Group Form =====
def mk_group_form(group: RedshiftGroup, all_users: list):
    gfrm = Card(
                CardHeader(
                    DivFullySpaced(
                        DivLAligned(
                            H3(f'{group.group_name}', cls=TextT.primary),
                        ),
                        LinkButton('All Groups', icon='arrow-left', href='/groups', cls=ButtonT.default),
                    )
                ),
                CardBody(
                    Div(mk_group_users(group, all_users), id='group-users'),
                ),
                cls='w-full mb-6'
        )

    return gfrm
