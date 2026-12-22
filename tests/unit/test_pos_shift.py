"""收銀交班／開關帳"""
from datetime import datetime, timedelta

from bson import ObjectId

from tests.unit.helpers import create_store


def _open(client, h, sid, cash=1000):
    return client.post('/pos/shift/open', headers=h, json={'store_id': sid, 'opening_cash': cash})


def _sale(db, sid, **kw):
    doc = {'store_id': ObjectId(sid), 'status': 'completed', 'payment_type': 'cash', 'total_amount': 100,
           'cash_amount': 100, 'change_amount': 0, 'created_at': datetime.utcnow(), 'items': []}
    doc.update(kw)
    return db['pos_orders'].insert_one(doc).inserted_id


def test_open_close_expected_and_difference(client, make_headers, db):
    sid = create_store()
    h = make_headers('cashier', store_ids=[sid])
    assert client.get(f'/pos/shift/current?store_id={sid}', headers=h).get_json()['data'] is None
    assert _open(client, h, sid, 1000).status_code == 201
    _sale(db, sid, total_amount=150, cash_amount=200, change_amount=50)        # 現金淨收 150
    _sale(db, sid, payment_type='card', total_amount=300, cash_amount=0)        # 刷卡不算現金
    _sale(db, sid, payment_type='mixed', total_amount=500, cash_amount=200, card_amount=300)
    _sale(db, sid, status='payment_failed', total_amount=999, cash_amount=999)  # 付款失敗不算
    _sale(db, sid, created_at=datetime.utcnow() - timedelta(days=1))           # 開班前的單
    # 開班前成交、班內退款的現金單：現金流出
    _sale(db, sid, status='refunded', total_amount=80, cash_amount=80,
          created_at=datetime.utcnow() - timedelta(days=1), refunded_at=datetime.utcnow())
    cur = client.get(f'/pos/shift/current?store_id={sid}', headers=h).get_json()['data']
    assert cur['cash_sales'] == 350 and cur['cash_refunds'] == 80
    assert cur['expected_cash'] == 1000 + 350 - 80
    assert cur['sales_count'] == 3
    r = client.post('/pos/shift/close', headers=h, json={'store_id': sid, 'counted_cash': 1260})
    d = r.get_json()['data']
    assert r.status_code == 200 and d['status'] == 'closed' and d['difference'] == -10
    assert client.get(f'/pos/shift/current?store_id={sid}', headers=h).get_json()['data'] is None


def test_only_one_open_shift_per_store(client, make_headers):
    sid = create_store()
    h = make_headers('cashier', store_ids=[sid])
    assert _open(client, h, sid).status_code == 201
    assert _open(client, h, sid).status_code == 409


def test_close_without_open_409_and_validation(client, make_headers):
    sid = create_store()
    h = make_headers('cashier', store_ids=[sid])
    assert client.post('/pos/shift/close', headers=h, json={'store_id': sid, 'counted_cash': 1}).status_code == 409
    assert _open(client, h, sid, 'abc').status_code == 400
    assert _open(client, h, sid, -1).status_code == 400
    _open(client, h, sid)
    assert client.post('/pos/shift/close', headers=h, json={'store_id': sid}).status_code == 400


def test_shift_store_isolation(client, make_headers):
    sa, sb = create_store(name='A'), create_store(name='B')
    ha, hb = make_headers('cashier', store_ids=[sa]), make_headers('operator', store_ids=[sb])
    assert _open(client, ha, sb).status_code == 404
    assert _open(client, ha, sa).status_code == 201
    assert _open(client, hb, sb).status_code == 201
    rows = client.get('/pos/shifts', headers=hb).get_json()['data']
    assert [r['store_id'] for r in rows] == [sb]
