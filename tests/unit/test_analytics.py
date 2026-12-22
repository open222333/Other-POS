"""[N10] 儀表板營業概況 /analytics/summary：台灣時間切日、營業額／客單價／退款／來源、熱銷品項、待處理數"""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

TZ = ZoneInfo('Asia/Taipei')


def test_period_start_uses_taipei_midnight():
    from app.analytics.view import _period_start
    # 台灣 2026-03-11（週三）09:00 → 今日起點＝台灣 03-11 00:00＝UTC 03-10 16:00
    now = datetime(2026, 3, 11, 9, 0, tzinfo=TZ)
    assert _period_start('day', now) == datetime(2026, 3, 10, 16, 0)
    assert _period_start('week', now) == datetime(2026, 3, 8, 16, 0)     # 週一 03-09 00:00
    assert _period_start('month', now) == datetime(2026, 2, 28, 16, 0)
    assert _period_start('year', now) == datetime(2025, 12, 31, 16, 0)
    with pytest.raises(ValueError):
        _period_start('decade', now)


def _sale(db, total, status='completed', source='pos', items=None, store_id=None, minutes_ago=1):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    from datetime import timedelta
    d = {'created_at': now - timedelta(minutes=minutes_ago), 'total_amount': total, 'status': status,
         'source': source, 'items': items or []}
    if store_id:
        from bson import ObjectId
        d['store_id'] = ObjectId(str(store_id))
    db['pos_orders'].insert_one(d)


def test_summary_revenue_avg_refund_and_sources(client, admin_headers, db):
    _sale(db, 100, items=[{'product_name': '麵線', 'quantity': 2, 'subtotal': 100}])
    _sale(db, 50, source='ubereats', items=[{'product_name': '紅茶', 'menu_item_name': '紅茶（大）',
                                             'quantity': 1, 'subtotal': 50}])
    _sale(db, 20, source='foodpanda', items=[{'product_name': '平台品名', 'menu_item_name': '',
                                              'quantity': 1, 'subtotal': 20}])   # 未對應菜單
    _sale(db, 30, status='refunded', items=[{'product_name': '退款品', 'quantity': 5, 'subtotal': 30}])
    r = client.get('/analytics/summary', headers=admin_headers)
    assert r.status_code == 200
    day = r.get_json()['data']['day']
    assert day['revenue'] == 170 and day['orders'] == 3
    assert day['refund_orders'] == 1 and day['refund_amount'] == 30
    assert day['by_source']['pos'] == {'orders': 1, 'amount': 100}
    assert day['by_source']['ubereats'] == {'orders': 1, 'amount': 50}
    names = [t['name'] for t in day['top_items']]
    assert names[0] == '麵線' and '紅茶（大）' in names and '退款品' not in names   # 外送以對應的菜單品名統計
    assert '平台品名' in names and '（未命名）' not in names                       # 未對應時用平台品名


def test_summary_avg_ticket(client, admin_headers, db):
    _sale(db, 100)
    _sale(db, 50)
    assert client.get('/analytics/summary', headers=admin_headers).get_json()['data']['day']['avg_ticket'] == 75


def test_summary_empty_no_division_error(client, admin_headers):
    day = client.get('/analytics/summary', headers=admin_headers).get_json()['data']['day']
    assert day['revenue'] == 0 and day['avg_ticket'] == 0 and day['top_items'] == []


def test_summary_pending_counts(client, admin_headers, db):
    db['customer_orders'].insert_many([{'status': 'pending'}, {'status': 'processing'}, {'status': 'completed'}])
    db['delivery_orders'].insert_many([{'status': 'new'}, {'status': 'confirmed'}])
    p = client.get('/analytics/summary', headers=admin_headers).get_json()['data']['pending']
    assert p == {'cust_orders': 2, 'delivery_orders': 1}


def test_summary_requires_login(client):
    assert client.get('/analytics/summary').status_code == 401


def test_summary_cached_per_store_scope(client, make_headers, db):
    """儀表板統計依店家範圍快取：A 店看不到 B 店，同一範圍第二次讀快取"""
    from tests.unit.helpers import create_store, create_sale
    sa, sb = create_store(name='A'), create_store(name='B')
    create_sale(total=100, store_id=sa)
    create_sale(total=300, store_id=sb)
    ha = make_headers('cashier', store_ids=[sa])
    assert client.get('/analytics/summary', headers=ha).get_json()['data']['day']['revenue'] == 100
    assert client.get('/analytics/summary', headers=make_headers('admin')).get_json()['data']['day']['revenue'] == 400
    create_sale(total=50, store_id=sa)            # 快取期間內新增：仍回快取值
    assert client.get('/analytics/summary', headers=ha).get_json()['data']['day']['revenue'] == 100
