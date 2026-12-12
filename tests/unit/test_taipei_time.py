"""營業日以台灣時間切日、POS 單號連號、反向代理取得真實 IP。"""
from datetime import datetime

from tests.unit.helpers import create_sale


def test_local_date_range_to_utc():
    from src.timeutil import local_date_range_to_utc
    f, t = local_date_range_to_utc('2026-01-02', '2026-01-02')
    assert f == datetime(2026, 1, 1, 16, 0)
    assert t.replace(microsecond=0) == datetime(2026, 1, 2, 15, 59, 59)
    assert local_date_range_to_utc('', '') == (None, None)


def test_sales_list_uses_taipei_day(client, make_headers):
    h = make_headers('admin')
    # 台灣 1/2 01:00（UTC 1/1 17:00）→ 屬於 1/2；台灣 1/1 23:00（UTC 1/1 15:00）→ 屬於 1/1
    early = create_sale(total=50, created_at=datetime(2026, 1, 1, 17, 0))
    create_sale(total=70, created_at=datetime(2026, 1, 1, 15, 0))
    r = client.get('/pos/sales?date_from=2026-01-02&date_to=2026-01-02', headers=h)
    assert r.status_code == 200
    ids = [o['_id'] for o in r.get_json()['data']]
    assert ids == [early]


def test_pos_order_no_is_sequential(db):
    from src.models.pos import PosOrder
    items = [{'product_name': 'A', 'quantity': 1, 'unit_price': 10}]
    a = PosOrder.create_sale(items, {'type': 'cash', 'cash_amount': 10}, 0, 't')['order']
    b = PosOrder.create_sale(items, {'type': 'cash', 'cash_amount': 10}, 0, 't')['order']
    assert a['order_no'].endswith('-0001') and b['order_no'].endswith('-0002')
    assert a['order_no'][:12] == b['order_no'][:12]


def test_proxy_fix_uses_forwarded_ip(app):
    """只信任 X-Forwarded-For 最後一段（nginx 填入的真實用戶端 IP），前面可被偽造的不採用"""
    from werkzeug.middleware.proxy_fix import ProxyFix
    from werkzeug.test import EnvironBuilder
    assert isinstance(app.wsgi_app, ProxyFix)
    seen = {}

    def inner(environ, start_response):
        seen['ip'] = environ['REMOTE_ADDR']
        start_response('200 OK', [])
        return [b'']

    wrapped = ProxyFix(inner, x_for=app.wsgi_app.x_for, x_proto=app.wsgi_app.x_proto)
    env = EnvironBuilder(environ_base={'REMOTE_ADDR': '172.18.0.5'},
                         headers={'X-Forwarded-For': '1.2.3.4, 203.0.113.9'}).get_environ()
    wrapped(env, lambda *a: None)
    assert seen['ip'] == '203.0.113.9'
