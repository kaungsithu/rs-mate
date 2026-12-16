from fasthtml.common import *
from monsterui.all import *
from version import __version__

__all__ = [
    'MainLayout', 'FormSectionDiv', 'HelpText', 'LinkButton', 'mk_brand',
    'mk_nav_bar', 'LabelList', 'BadgeList', 'SelectOptions',
    'RemovableList', 'ListAddRemove', 'mk_csrf_field', 'APP_CSS',
    'APP_JS', 'SearchBar', 'PageControls', 'SkeletonRows',
    'ObjectPicker', 'StatCard', 'DeleteButton',
]

# ===== M6 admin shell styling =====
# One stylesheet over MonsterUI: sidebar layout, cards, badges,
# skeleton shimmer for htmx loads, dark mode via html.dark variables.
APP_CSS = """
:root{--rs-bg:#f6f7fb;--rs-card:#fff;--rs-border:#e5e7f0;--rs-text:#171a26;
--rs-muted:#6b7280;--rs-accent:#7c3aed;--rs-accent-soft:#ede9fe}
html.dark{--rs-bg:#0f1117;--rs-card:#171a24;--rs-border:#262b3a;
--rs-text:#e6e8f0;--rs-muted:#9aa3b2;--rs-accent:#a78bfa;
--rs-accent-soft:#2a2145}
body{background:var(--rs-bg);color:var(--rs-text)}
.rs-shell{display:flex;min-height:100vh}
.rs-sidebar{width:228px;flex:0 0 228px;background:var(--rs-card);
border-right:1px solid var(--rs-border);padding:20px 14px;
position:sticky;top:0;height:100vh;display:flex;flex-direction:column;gap:4px}
.rs-main{flex:1;min-width:0;padding:24px 28px 48px}
.rs-brand{font-size:22px;font-weight:800;letter-spacing:-.02em;
color:var(--rs-accent);padding:2px 10px 4px}
.rs-brand-sub{font-size:12px;color:var(--rs-muted);padding:0 10px 16px}
.rs-nav a{display:flex;align-items:center;gap:10px;padding:9px 10px;
border-radius:10px;color:var(--rs-text);text-decoration:none;font-weight:550}
.rs-nav a:hover{background:var(--rs-accent-soft)}
.rs-nav a.active{background:var(--rs-accent);color:#fff}
.rs-topbar{display:flex;justify-content:space-between;align-items:center;
margin-bottom:18px;gap:12px;flex-wrap:wrap}
.rs-card{background:var(--rs-card);border:1px solid var(--rs-border);
border-radius:16px;box-shadow:0 1px 3px rgba(16,18,40,.06);padding:20px}
.uk-card{background:var(--rs-card);border:1px solid var(--rs-border);
border-radius:16px;box-shadow:0 1px 3px rgba(16,18,40,.06)}
.rs-badge{display:inline-block;padding:2px 9px;margin:1px 2px;
border-radius:999px;background:var(--rs-accent-soft);
color:var(--rs-accent);font-size:12px;font-weight:600;white-space:nowrap}
.rs-badge-more{background:transparent;color:var(--rs-muted);
border:1px dashed var(--rs-border)}
.rs-table{width:100%;border-collapse:collapse}
.rs-table th{text-align:left;font-size:12px;text-transform:uppercase;
letter-spacing:.06em;color:var(--rs-muted);padding:10px 12px;
border-bottom:1px solid var(--rs-border)}
.rs-table td{padding:10px 12px;border-bottom:1px solid var(--rs-border);
vertical-align:middle}
.rs-table tbody tr:hover{background:var(--rs-accent-soft)}
.rs-search{position:relative}
.rs-search input{width:320px;max-width:70vw;padding:9px 12px 9px 36px;
border:1px solid var(--rs-border);border-radius:10px;
background:var(--rs-card);color:var(--rs-text)}
.rs-search .rs-kbd{position:absolute;right:10px;top:50%;
transform:translateY(-50%);color:var(--rs-muted);font-size:12px;
border:1px solid var(--rs-border);border-radius:6px;padding:0 6px}
.rs-pager{display:flex;align-items:center;gap:10px;flex-wrap:wrap;
margin-top:14px;color:var(--rs-muted);font-size:14px}
.rs-pager a,.rs-pager button{padding:6px 12px;border:1px solid var(--rs-border);
border-radius:9px;background:var(--rs-card);color:var(--rs-text);
text-decoration:none;cursor:pointer}
.rs-pager a[aria-disabled=true]{opacity:.4;pointer-events:none}
.rs-skeleton{height:18px;border-radius:6px;margin:10px 0;
background:linear-gradient(90deg,var(--rs-border) 25%,var(--rs-accent-soft) 50%,var(--rs-border) 75%);
background-size:200% 100%;animation:rs-shimmer 1.2s infinite}
@keyframes rs-shimmer{to{background-position:-200% 0}}
.htmx-indicator{opacity:0;transition:opacity .15s}
.htmx-request .htmx-indicator,.htmx-request.htmx-indicator{opacity:1}
.rs-stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));
gap:14px;margin-bottom:18px}
.rs-stat-num{font-size:26px;font-weight:800}
.rs-stat-label{color:var(--rs-muted);font-size:13px}
#schema-nav{max-height:440px;overflow-y:auto}
@media(max-width:820px){.rs-sidebar{display:none}.rs-main{padding:16px}}
"""

APP_JS = """
// Theme: respect saved choice, else OS preference.
(function(){var t=localStorage.getItem('rsmate-theme');
if(t==='dark'||(!t&&matchMedia('(prefers-color-scheme: dark)').matches))
document.documentElement.classList.add('dark');})();
function rsToggleTheme(){var d=document.documentElement.classList.toggle('dark');
localStorage.setItem('rsmate-theme',d?'dark':'light');}
// '/' focuses the list search (unless already typing).
document.addEventListener('keydown',function(e){
if(e.key==='/'&&!/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)){
var s=document.querySelector('.rs-search input');
if(s){e.preventDefault();s.focus();s.select();}}});
"""


def MainLayout(*c, nav_btns=True, active_btn=None, session=None, **kwargs):
    csrf_meta = ()
    if session is not None:
        from middleware import get_csrf_token
        csrf_meta = (Meta(name='csrf-token',
                          content=get_csrf_token(session)),)
    if nav_btns:
        body = Div(
            mk_sidebar(active_btn),
            Div(mk_topbar(active_btn, session=session),
                Div(*c, id='app-area'), cls='rs-main'),
            cls='rs-shell')
    else:
        body = Div(Div(*c, id='app-area', cls='rs-main'),
                   cls='rs-shell', style='justify-content:center')
    return (Title('RSMate — Redshift access, managed'), *csrf_meta, body)


def mk_brand():
    return Div(Div('RSMate', cls='rs-brand'),
               Div(f'Redshift access, managed · v{__version__}', cls='rs-brand-sub'))


def _nav_link(label, icon, href, active):
    return A(UkIcon(icon), Span(label), href=href,
             cls='active' if active else '')


def mk_sidebar(active_btn=None):
    active = active_btn or 'users'
    return Div(
        mk_brand(),
        Nav(_nav_link('Users', 'users', '/users', active == 'users'),
            _nav_link('Roles', 'user-cog', '/roles', active == 'roles'),
            _nav_link('Groups', 'users-round', '/groups',
                      active == 'groups'),
            cls='rs-nav'),
        Div(style='flex:1'),
        Nav(_nav_link('Switch database', 'arrow-left-right', '/', False),
            cls='rs-nav'),
        cls='rs-sidebar', id='nav-bar')


def mk_topbar(active_btn=None, session=None):
    titles = {'users': 'Users', 'roles': 'Roles', 'groups': 'Groups'}
    identity = ''
    if session is not None:
        try:
            from redshift.database import Redshift
            rs = Redshift.load_db_info(session)
            if rs is not None:
                identity = rs.identity_label()
        except Exception:
            identity = ''
    return Div(
        Div(H2(titles.get(active_btn or 'users', 'RSMate'),
               style='margin:0;font-weight:800'),
            P(identity, cls=TextPresets.muted_sm) if identity else ''),
        Button(UkIcon('moon'), ' Theme', onclick='rsToggleTheme()',
               cls=ButtonT.default, title='Toggle dark / light'),
        cls='rs-topbar')


def mk_nav_bar(nav_btns=True, active_btn=None):
    # Back-compat shim; MainLayout renders sidebar + topbar now.
    return mk_sidebar(active_btn) if nav_btns else Div()


# Form Components
def FormSectionDiv(*c, cls='space-y-2', **kwargs):
    return Div(*c, cls=cls, **kwargs)


def HelpText(c):
    return P(c, cls=TextPresets.muted_sm)


def LinkButton(*c, icon: str, href: str = '#', cls=(), **kw):
    return A(Span(UkIcon(icon), cls='mr-2 size-4'), *c,
             cls=('uk-btn',) + tuple(cls) if isinstance(cls, (list, tuple))
             else ('uk-btn', cls), href=href, **kw)


def StatCard(label, value):
    return Div(Div(f'{value:,}' if isinstance(value, int) else value,
                   cls='rs-stat-num'),
               Div(label, cls='rs-stat-label'), cls='rs-card')


def SkeletonRows(n=5):
    return Div(*[Div(cls='rs-skeleton') for _ in range(n)],
               cls='htmx-indicator', id='list-skeleton',
               aria_hidden='true')


def SearchBar(action, search='', placeholder='Search…',
              target='#list-area', per_page=50):
    """Server-side search: debounced htmx GET, URL stays shareable."""
    return Form(
        Div(Input(name='q', value=search or '', placeholder=placeholder,
                  cls='rs-search-input', autocomplete='off',
                  hx_get=action, hx_target=target, hx_swap='innerHTML',
                  hx_trigger='input changed delay:300ms, search',
                  hx_include='closest form', hx_push_url='true',
                  hx_indicator='#list-skeleton'),
            Span('/', cls='rs-kbd'), cls='rs-search'),
        Hidden(name='per_page', value=per_page),
        method='get', action=action)


def PageControls(page, action, target='#list-area'):
    """Prev/next + range + page-size, all server-side via htmx."""
    def link(label, p, disabled=False):
        qs = f'?q={page.search}&page={p}&per_page={page.per_page}'
        return A(label, href=f'{action}{qs}',
                 hx_get=f'{action}{qs}', hx_target=target,
                 hx_swap='innerHTML', hx_push_url='true',
                 hx_indicator='#list-skeleton',
                 aria_disabled='true' if disabled else 'false')
    sizes = Select(
        *[Option(str(n), value=n,
                 selected=(n == page.per_page))
          for n in (25, 50, 100)],
        name='per_page', aria_label='Rows per page',
        hx_get=action, hx_target=target, hx_swap='innerHTML',
        hx_include='closest .rs-pager-form', hx_push_url='true')
    return Form(
        Div(Span(page.range_text),
            link('← Prev', page.page - 1, not page.has_prev),
            Span(f'Page {page.page} of {page.pages}'),
            link('Next →', page.page + 1, not page.has_next),
            Label('Rows ', sizes),
            Hidden(name='q', value=page.search or ''),
            cls='rs-pager'),
        cls='rs-pager-form', method='get', action=action)


def ObjectPicker(schema, kind, options, select_id, placeholder,
                 truncated=False, vals=None):
    """Select capped at first options + server-side search beyond.

    kind: tables|views|functions (functions include procedures).
    Typing in the search box replaces the select's options via
    /objects/{schema}/{kind}?q= (LIMIT 50 in SQL).
    """
    return Div(
        Input(placeholder=f'Search {kind}…', cls='rs-obj-search',
              autocomplete='off',
              hx_get=f'/objects/{schema}/{kind}',
              hx_trigger='input changed delay:300ms',
              hx_target=f'#{select_id}', hx_swap='innerHTML',
              name='q'),
        Select(*SelectOptions(options, vals), id=select_id, name=select_id,
               placeholder=placeholder),
        (P('Showing first matches — search to narrow.',
           cls=TextPresets.muted_sm) if truncated else ''),
        cls='space-y-2')


def DeleteButton(url, row_id, label):
    """Delete with htmx confirmation. Replaces a full modal per row
    (50 modals/page was most of the list HTML); server still requires
    ?confirm=delete, which is baked into the URL here."""
    return Button(UkIcon('trash-2'),
                  cls=(ButtonT.destructive, ButtonT.xs),
                  title=f'Delete {label}',
                  hx_delete=url, hx_target=f'#{row_id}',
                  hx_swap='outerHTML',
                  hx_confirm=f'Delete {label}? This cannot be undone.')


# ===== Lists and Selects =====

def LabelList(labels: list):
    return Span(*[Label(l, cls=(TextT.sm, 'mx-1')) for l in labels])


def BadgeList(labels, cap=6):
    """Badges with a cap so a user in 200 groups can't blow up a row."""
    labels = sorted(labels or [])
    if not labels:
        return Span('-', cls=TextT.muted)
    shown = [Span(l, cls='rs-badge') for l in labels[:cap]]
    if len(labels) > cap:
        shown.append(Span(f'+{len(labels) - cap} more',
                          cls='rs-badge rs-badge-more',
                          title=', '.join(labels[cap:])))
    return Span(*shown)


def SelectOptions(items: list, vals: list = None):
    if vals:
        return [Option(item, value=val) for item, val in zip(items, vals)]
    return [Option(item, value=item) for item in items]


def RemovableList(items: list, id: str, hx_post: str, hx_target: str):
    return Ul(*[Li(
        DivHStacked(
            UkIconLink('trash-2', button=True, cls=ButtonT.destructive,
                       id=f'btn-remove-{id}-{item}', name=item,
                       hx_post=hx_post, hx_target=hx_target,
                       hx_swap='outerHTML'),
            Strong(item)
        )) for item in sorted(items)], cls=ListT.bullet, id=id)


def ListAddRemove(*options, items, placeholder, id, ls_id, add_hx_post,
                  remove_hx_post, search_url=None):
    """Add/remove list; options capped server-side, search_url refills
    the select via htmx so 2,000 users never render as 2,000 options."""
    search = ()
    if search_url:
        search = (Input(placeholder='Search to add…', name='q',
                        autocomplete='off', hx_get=search_url,
                        hx_trigger='input changed delay:300ms',
                        hx_target=f'#{id}', hx_swap='innerHTML'),)
    return Grid(
        DivFullySpaced(
            Div(*search,
                Select(*options, placeholder=placeholder,
                       id=id, name=id, searchable=True, cls='w-full'),
                cls='space-y-2 w-full'),
            Button('Add', id=f'btn-add-{id}',
                   hx_post=add_hx_post, hx_target=f'#{ls_id}',
                   hx_swap='outerHTML'),
            cls='space-x-4'),
        RemovableList(items, id=ls_id, hx_post=remove_hx_post,
                      hx_target=f'#{ls_id}'),
        id=f'grid{id}')


def mk_csrf_field(session: dict) -> Input:
    from middleware import get_csrf_token
    return Input(type='hidden', name='_csrf_token',
                 value=get_csrf_token(session))
