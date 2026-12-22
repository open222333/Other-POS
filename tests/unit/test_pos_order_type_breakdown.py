"""[P11] 訂單類型、[P10] 每小時營業額（台灣時間）與品項排行"""
from datetime import datetime

import pytest


def _sale(client, headers, **over):
    body = {'items': [{'product_name': '麵線', 'quantity': 1, 'unit_price': 60}],
            'payment': {'type': 'cash', 'cash_amount': 100}}
    body.update(over)
    return client.post('/pos/sale', json=body, headers=headers)


def test_checkout_saves_order_type(client, admin_headers, db):
    assert _sale(client, admin_headers, order_type='takeout').status_code == 201
    assert db['pos_orders'].find_one()['order_type'] == 'takeout'


def test_checkout_without_order_type_still_ok(client, admin_headers, db):
    assert _sale(client, admin_headers).status_code == 201       # 舊版前端相容
    assert 'order_type' not in db['pos_orders'].find_one()


def test_checkout_bad_order_type_400(client, admin_headers, db):
    assert _sale(client, admin_headers, order_type='xx').status_code == 400
    assert db['pos_orders'].count_documents({}) == 0


def _doc(ts, total, items, order_type=None, status='completed'):
    d = {'created_at': ts, 'total_amount': total, 'status': status, 'items': items}
    if order_type:
        d['order_type'] = order_type
    return d


def test_breakdown_hourly_taipei_top_items_and_types(db):
    from src.models.pos import PosOrder
    db['pos_orders'].insert_many([
        # UTC 01-01 17:30 = 台灣 01-02 01:30 → 1 時
        _doc(datetime(2026, 1, 1, 17, 30), 120,
             [{'product_name': '麵線', 'quantity': 2, 'subtotal': 120}], 'dine_in'),
        # UTC 01-02 04:10 = 台灣 12:10 → 12 時
        _doc(datetime(2026, 1, 2, 4, 10), 95,
             [{'product_name': '麵線', 'quantity': 1, 'subtotal': 60},
              {'product_name': '紅茶', 'quantity': 1, 'subtotal': 35}], 'takeout'),
        _doc(datetime(2026, 1, 2, 4, 20), 35, [{'product_name': '紅茶', 'quantity': 1, 'subtotal': 35}]),
        _doc(datetime(2026, 1, 2, 4, 30), 999, [{'product_name': '退款品', 'quantity': 9, 'subtotal': 999}],
             'dine_in', status='refunded'),
    ])
    r = PosOrder.breakdown(datetime(2026, 1, 1), datetime(2026, 1, 3))
    assert len(r['hourly']) == 24
    assert r['hourly'][1] == {'hour': 1, 'orders': 1, 'amount': 120}
    assert r['hourly'][12] == {'hour': 12, 'orders': 2, 'amount': 130}
    assert r['top_items'][0] == {'name': '麵線', 'quantity': 3, 'amount': 180}
    assert {t['name'] for t in r['top_items']} == {'麵線', '紅茶'}      # 不含已退款
    types = {t['order_type']: t for t in r['by_order_type']}
    assert types['dine_in']['orders'] == 1 and types['takeout']['label'] == '外帶'
    assert types['']['label'] == '未分類'


def test_breakdown_store_filter(db):
    from bson import ObjectId
    from src.models.pos import PosOrder
    sa, sb = ObjectId(), ObjectId()
    db['pos_orders'].insert_many([
        {**_doc(datetime(2026, 1, 2, 4), 10, []), 'store_id': sa},
        {**_doc(datetime(2026, 1, 2, 4), 20, []), 'store_id': sb},
    ])
    r = PosOrder.breakdown(datetime(2026, 1, 1), datetime(2026, 1, 3), store_filter={'store_id': sa})
    assert sum(h['amount'] for h in r['hourly']) == 10


def test_breakdown_by_payment(db):
    from src.models.pos import PosOrder
    rows = [('cash', 100), ('cash', 50), ('linepay', 80), ('zpay', 30)]
    db['pos_orders'].insert_many([{**_doc(datetime(2026, 1, 2, 3), t, []), 'payment_type': p} for p, t in rows]
                                 + [{**_doc(datetime(2026, 1, 2, 3), 999, [], status='refunded'), 'payment_type': 'cash'}])
    r = PosOrder.breakdown(datetime(2026, 1, 1), datetime(2026, 1, 3))
    assert {x['payment_type']: (x['orders'], x['amount']) for x in r['by_payment']} == \
        {'cash': (2, 150), 'linepay': (1, 80), 'zpay': (1, 30)}
