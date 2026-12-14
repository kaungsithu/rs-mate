"""M6 performance + UI tests.

Query-count ceilings are measured against the synthetic large catalog
(2,000 users / 500 roles / 500 groups / 50 schemas / 10,000 tables)
from scripts/benchmark_large_catalog.py: list pages must stay O(1)
queries regardless of catalog size, detail schema tabs one query.
"""
import importlib.util
import pathlib

import pytest
from fasthtml.common import to_xml

from redshift import cache, catalog
from redshift.privilege import diff_privileges

_spec = importlib.util.spec_from_file_location(
    'benchmark_large_catalog',
    pathlib.Path(__file__).parents[2] / 'scripts'
    / 'benchmark_large_catalog.py')
_bench = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_bench)
FakeCatalog = _bench.FakeCatalog


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.invalidate()
    yield
    cache.invalidate()


@pytest.fixture
def fake():
    return FakeCatalog(latency_s=0)


# ===== Query-count ceilings (the N+1 kill) =====

def test_users_page_constant_queries(fake):
    page = catalog.users_page(fake, page=1, per_page=50)
    assert fake.query_count == 4  # count + page + groups + roles badges
    assert len(page.items) == 50 and page.total == 2000
    assert page.items[0].groups and page.items[0].roles


def test_roles_page_constant_queries(fake):
    page = catalog.roles_page(fake, page=1, per_page=50)
    assert fake.query_count == 4
    assert len(page.items) == 50 and page.total == 500


def test_groups_page_constant_queries(fake):
    page = catalog.groups_page(fake, page=1, per_page=50)
    assert fake.query_count == 3
    assert len(page.items) == 50 and page.total == 500


def test_schema_relations_one_query(fake):
    rel = catalog.schema_relations(fake, 'schema_00')
    assert fake.query_count == 1
    assert len(rel['tables']) == 200 and len(rel['views']) == 20
    # second call served from metadata cache
    catalog.schema_relations(fake, 'schema_00')
    assert fake.query_count == 1


# ===== Pagination + search =====

def test_pagination_slices_and_clamps(fake):
    p2 = catalog.users_page(fake, page=2, per_page=50)
    assert p2.items[0].user_name == 'user_0050'
    assert p2.pages == 40 and p2.has_prev and p2.has_next
    assert p2.range_text == '51–100 of 2,000'
    big = catalog.users_page(fake, page=1, per_page=100000)
    assert big.per_page == catalog.MAX_PER_PAGE
    assert len(big.items) == catalog.MAX_PER_PAGE


def test_search_pushes_pattern_and_counts(fake):
    page = catalog.users_page(fake, search='user_199', page=1)
    assert page.total == 10  # user_1990..user_1999
    assert all('user_199' in u.user_name for u in page.items)
    # pattern is a bound, escaped parameter -- never interpolated
    assert all('user_199' not in q for q, _ in fake.seen)



def test_like_pattern_escapes_wildcards():
    assert catalog.like_pattern('a%b_c\\d') == '%a\\%b\\_c\\\\d%'
    assert catalog.like_pattern('') == '%%'


def test_schemas_page(fake):
    page = catalog.schemas_page(fake, search='schema_0', per_page=25)
    assert page.total == 10 and len(page.items) == 10


# ===== Metadata cache =====

def test_name_lists_cached_then_invalidated(fake):
    assert len(catalog.schema_names(fake)) == 50
    n = fake.query_count
    catalog.schema_names(fake)
    catalog.group_names(fake)
    catalog.group_names(fake)
    assert fake.query_count == n + 1  # only first group fetch queries
    cache.invalidate(fake)
    catalog.schema_names(fake)
    assert fake.query_count == n + 2


def test_write_invalidates_cache(fake):
    from redshift.database import Redshift
    rs = Redshift(host='fake', name='dev', user='admin', pwd='x',
                  sslmode='disable')
    rs.execute_query = fake.execute_query
    catalog.schema_names(rs)
    assert fake.query_count == 1
    # successful DDL through execute_cmd drops cached metadata
    rs.run_sql = lambda q, a=None, fetch=True: -1
    assert rs.execute_cmd('CREATE USER bob PASSWORD \'x\';') is True
    catalog.schema_names(rs)
    assert fake.query_count == 2


def test_search_names_caps_options():
    names = [f'user_{i:04d}' for i in range(2000)]
    hits, total = catalog.search_names(names, 'user_1', limit=50)
    assert len(hits) == 50 and total == 1000


# ===== Scoped privilege diff (lazy tabs safety) =====

def _priv(schema, obj, priv):
    return {'schema_name': schema, 'object_name': obj,
            'object_type': 'TABLE', 'privilege_type': priv}


def test_diff_scoped_to_loaded_schemas():
    current = [_priv('sales', 't1', 'SELECT'),
               _priv('hr', 't2', 'SELECT')]
    selected = []  # admin unchecked everything in sales tab
    grant, revoke = diff_privileges(current, selected, {'sales'})
    assert grant == []
    assert revoke == [_priv('sales', 't1', 'SELECT')]  # hr untouched


def test_diff_grants_new_only():
    current = [_priv('sales', 't1', 'SELECT')]
    selected = [_priv('sales', 't1', 'SELECT'),
                _priv('sales', 't1', 'INSERT')]
    grant, revoke = diff_privileges(current, selected, {'sales'})
    assert grant == [_priv('sales', 't1', 'INSERT')] and revoke == []


# ===== Rendering caps =====

def test_user_table_renders_one_page_no_badge_queries(fake):
    from components.user import mk_user_table
    page = catalog.users_page(fake, per_page=50)
    html = to_xml(mk_user_table(page.items, page=page))
    assert html.count('id="user-row-') == 50
    assert '/user-groups/' not in html and '/user-roles/' not in html
    assert '1–50 of 2,000' in html
    assert 'hx-get="/users' in html  # server-side search/pager


def test_badge_list_caps():
    from components.common import BadgeList
    html = to_xml(BadgeList([f'g{i}' for i in range(20)]))
    assert '+14 more' in html


def test_layout_has_sidebar_and_theme():
    from components.common import MainLayout
    html = to_xml(MainLayout('content', active_btn='roles'))
    assert 'rs-sidebar' in html and 'rsToggleTheme' in html
    assert 'Switch database' in html


def test_schema_content_lazy_and_loaded_marker(fake):
    from components.user import mk_user_privileges
    from redshift.user import RedshiftUser
    user = RedshiftUser(user_name='alice', user_id=1000,
                        super_user=False, privileges=[])
    html = to_xml(mk_user_privileges(user, ['sales', 'hr'], None))
    assert 'hx-get="/user/schema-content/1000/sales"' in html
    assert 'hx-trigger="load"' in html
