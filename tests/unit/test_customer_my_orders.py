"""顧客點餐頁改為輪詢 GET /customer-order/my-orders（不再用 SSE 長連線佔執行緒）。"""
from src.models.customer_order import CustomerOrder
from src.models.table_session import TableSession


def _get(client, token, v=''):
    r = client.get(f'/customer-order/my-orders?token={token}&v={v}')
    assert r.status_code == 200
    assert r.headers['Cache-Control'] == 'no-store'
    return r.get_json()


def test_returns_only_this_table_orders(client):
    tok = TableSession.get_or_create('A1')
    CustomerOrder.create('A1', [{'item_name': '麵線', 'qty': 1, 'price': 60}], 60)
    CustomerOrder.create('B2', [{'item_name': '麵線', 'qty': 1, 'price': 60}], 60)
    d = _get(client, tok)
    assert d['closed'] is False and d['table_no'] == 'A1'
    assert [o['table_no'] for o in d['orders']] == ['A1']
    assert d['version']


def test_unchanged_when_version_matches(client):
    tok = TableSession.get_or_create('A1')
    CustomerOrder.create('A1', [], 10)
    v = _get(client, tok)['version']
    d = _get(client, tok, v)
    assert d['unchanged'] is True and 'orders' not in d
    CustomerOrder.create('A1', [], 20)                  # 有新單 → version 變、回完整資料
    d2 = _get(client, tok, v)
    assert d2.get('unchanged') is None and len(d2['orders']) == 2


def test_closed_after_session_closed(client):
    tok = TableSession.get_or_create('A1')
    assert _get(client, tok)['closed'] is False
    TableSession.close('A1')
    assert _get(client, tok) == {'success': True, 'closed': True}


def test_unknown_token_is_closed_not_401(client):
    # 不回 401：前端 axios 攔截器遇 401 會嘗試 refresh／導向登入頁
    assert _get(client, 'nope')['closed'] is True
    assert _get(client, '')['closed'] is True


def test_old_sse_endpoint_removed(client):
    # 舊網址現在落到需登入的 GET /<oid>：回錯誤狀態，舊頁面的 EventSource 收到後即停止重連
    r = client.get('/customer-order/customer-stream?token=x')
    assert r.status_code in (401, 404)
    assert 'text/event-stream' not in r.headers.get('Content-Type', '')


def test_orders_version_changes_and_is_store_scoped(client, make_headers, db):
    """後台訂單頁輪詢用版本：本店有新單或狀態變更才會變，他店變動不影響"""
    from datetime import datetime
    from bson import ObjectId
    from tests.unit.helpers import create_store
    sa, sb = create_store(name='A'), create_store(name='B')
    h = make_headers('operator', store_ids=[sa])
    v0 = client.get('/customer-order/version', headers=h).get_json()['version']
    db['customer_orders'].insert_one({'store_id': ObjectId(sb), 'status': 'pending',
                                      'created_at': datetime.utcnow(), 'updated_at': datetime.utcnow()})
    assert client.get('/customer-order/version', headers=h).get_json()['version'] == v0
    oid = db['customer_orders'].insert_one({'store_id': ObjectId(sa), 'status': 'pending',
                                            'created_at': datetime(2026, 1, 1), 'updated_at': datetime(2026, 1, 1)}).inserted_id
    v1 = client.get('/customer-order/version', headers=h).get_json()['version']
    assert v1 != v0
    db['customer_orders'].update_one({'_id': oid}, {'$set': {'updated_at': datetime(2026, 1, 2)}})
    assert client.get('/customer-order/version', headers=h).get_json()['version'] != v1


def test_qr_refresh_bad_ttl_400(client, admin_headers):
    r = client.post('/customer-order/tokens/refresh', headers=admin_headers, json={'ttl_hours': 'abc'})
    assert r.status_code == 400


def test_qr_auto_refresh_runs_once_under_lock(db):
    """到期時兩個請求同時觸發：只有拿到鎖的那個重產 token"""
    from datetime import datetime, timedelta
    from src.models.settings import SystemSettings
    from app.customer_order.view import _maybe_auto_refresh_tokens
    import src.redis_client as rc
    SystemSettings.set('qr_token_ttl_hours', 1)
    SystemSettings.set('qr_token_last_refresh', (datetime.utcnow() - timedelta(hours=2)).isoformat())
    SystemSettings.set('table_tokens', {'1': {'token': 'old', 'label': '1'}})
    rc.get_redis().set('lock:qr_auto_refresh', '1')          # 另一個請求正在刷新
    _maybe_auto_refresh_tokens()
    assert SystemSettings.get('table_tokens')['1']['token'] == 'old'
    rc.get_redis().delete('lock:qr_auto_refresh')
    _maybe_auto_refresh_tokens()
    assert SystemSettings.get('table_tokens')['1']['token'] != 'old'
