"""
店家隔離自動把關：所有寫入路由與含 <id> 的路由都必須標明隔離方式
（@store_scoped、@require_hq 或 @isolation(kind, 原因)，見 src/permissions.py）。
新增端點忘了標記時這裡會失敗：請先確認端點內有做店家過濾／所有權驗證，再加上標記。
"""
from src.permissions import ISOLATION_KINDS

_SKIP_PREFIX = ('static', 'flasgger')


def _routes(app):
    for r in app.url_map.iter_rules():
        methods = set(r.methods) - {'HEAD', 'OPTIONS'}
        if r.endpoint.startswith(_SKIP_PREFIX):
            continue
        if methods & {'POST', 'PUT', 'PATCH', 'DELETE'} or '<' in r.rule:
            yield r, methods


def test_every_write_or_id_route_has_isolation_marker(app):
    missing = []
    for r, methods in _routes(app):
        mark = getattr(app.view_functions[r.endpoint], '_isolation', None)
        if not mark:
            missing.append(f"{','.join(sorted(methods))} {r.rule} ({r.endpoint})")
    assert not missing, '以下路由沒有店家隔離標記：\n' + '\n'.join(sorted(missing))


def test_markers_are_valid_and_explained(app):
    for r, _ in _routes(app):
        kind, reason = app.view_functions[r.endpoint]._isolation
        assert kind in ISOLATION_KINDS
        if kind not in ('store', 'hq'):
            assert reason, f'{r.rule} 標記為 {kind}，需寫明原因'


def test_public_markers_only_on_unauthenticated_routes(app, client):
    """標成 public 的端點不帶 JWT 也不能回 401（否則應該改標 store／self）"""
    for r, methods in _routes(app):
        kind, _ = app.view_functions[r.endpoint]._isolation
        if kind != 'public' or '<' in r.rule:
            continue
        m = sorted(methods)[0].lower()
        assert getattr(client, m)(r.rule, json={}).status_code != 401, r.rule


def test_menu_create_other_store_404(client, make_headers):
    from tests.unit.helpers import create_store
    sa, sb = create_store(name='A'), create_store(name='B')
    h = make_headers('admin', store_ids=[sa])
    assert client.post('/menu/', headers=h, json={'name': 'x', 'store_id': sb}).status_code == 404
    r = client.post('/menu/', headers=h, json={'name': 'y'})
    assert r.status_code == 201


def test_sales_import_requires_hq(client, make_headers):
    from tests.unit.helpers import create_store
    h = make_headers('admin', store_ids=[create_store()])
    assert client.post('/pos/sales/import', headers=h, json=[{'order_no': 'X'}]).status_code == 403
