"""全支付／LINE Pay 結帳（以假 provider 取代外部 API）"""
import pytest

import src.services.pos_service as svc


class FakeProvider:
    def __init__(self):
        self.calls = []

    def charge(self, **kw):
        self.calls.append(kw)
        return {'returnCode': '0000', 'transactionId': 'ZP-TXN-1', 'info': {'transactionId': 'LP-TXN-1'}}


def _body(pay):
    return {'items': [{'product_name': '麵線', 'quantity': 2, 'unit_price': 60}], 'payment': pay}


@pytest.mark.parametrize('field', ['zpay_code', 'linepay_key'])   # 新版送 zpay_code；舊版頁面送 linepay_key
def test_zpay_checkout_ok(client, admin_headers, db, monkeypatch, field):
    fake = FakeProvider()
    monkeypatch.setattr(svc, 'get_zpay', lambda: fake)
    r = client.post('/pos/sale', headers=admin_headers, json=_body({'type': 'zpay', field: 'QR123'}))
    assert r.status_code == 201, r.get_json()
    assert fake.calls[0]['qr_code'] == 'QR123' and fake.calls[0]['amount'] == 120
    assert db['pos_orders'].find_one()['provider_txn_id'] == 'ZP-TXN-1'


def test_zpay_without_code_400(client, admin_headers, monkeypatch):
    monkeypatch.setattr(svc, 'get_zpay', lambda: FakeProvider())
    r = client.post('/pos/sale', headers=admin_headers, json=_body({'type': 'zpay'}))
    assert r.status_code == 400


def test_linepay_checkout_ok(client, admin_headers, db, monkeypatch):
    fake = FakeProvider()
    monkeypatch.setattr(svc, 'get_linepay', lambda: fake)
    r = client.post('/pos/sale', headers=admin_headers, json=_body({'type': 'linepay', 'linepay_key': 'K1'}))
    assert r.status_code == 201, r.get_json()
    assert fake.calls[0]['one_time_key'] == 'K1'


# ── 先建 pending 單再扣款、失敗補償、冪等 ─────────────────────────

class _Resp(dict):
    pass


class ScriptedProvider:
    """charge／refund 依設定回成功、拒絕或丟例外"""
    def __init__(self, charge='ok', refund='ok'):
        self.charge_mode, self.refund_mode = charge, refund
        self.calls, self.refunds = [], []

    def charge(self, **kw):
        self.calls.append(kw)
        if self.charge_mode == 'raise':
            raise ConnectionError('timeout')
        if self.charge_mode == 'decline':
            return {'returnCode': '1150', 'returnMessage': '餘額不足'}
        return {'returnCode': '0000', 'transactionId': 'ZP-1'}

    def refund(self, txn_id, amount):
        self.refunds.append((txn_id, amount))
        if self.refund_mode == 'decline':
            return {'returnCode': '9999', 'returnMessage': 'no'}
        return {'returnCode': '0000'}


def _zpay(monkeypatch, **kw):
    p = ScriptedProvider(**kw)
    monkeypatch.setattr(svc, 'get_zpay', lambda: p)
    return p


def test_charge_uses_order_no_and_completes(client, admin_headers, db, monkeypatch):
    p = _zpay(monkeypatch)
    r = client.post('/pos/sale', headers=admin_headers, json=_body({'type': 'zpay', 'zpay_code': 'Q'}))
    assert r.status_code == 201
    doc = db['pos_orders'].find_one()
    assert doc['status'] == 'completed'
    assert p.calls[0]['order_id'] == doc['order_no']      # 第三方 orderId 用單號，不會同秒撞號
    assert 'zpay_code' not in str(doc)                   # 不保存顧客付款碼


def test_charge_declined_marks_failed(client, admin_headers, db, monkeypatch):
    _zpay(monkeypatch, charge='decline')
    r = client.post('/pos/sale', headers=admin_headers,
                    json={**_body({'type': 'zpay', 'zpay_code': 'Q'}), 'client_request_id': 'req-1'})
    assert r.status_code == 400 and '餘額不足' in r.get_json()['message']
    doc = db['pos_orders'].find_one()
    assert doc['status'] == 'payment_failed' and 'client_request_id' not in doc
    # 失敗後用同一個鍵重試，可以重新結帳
    _zpay(monkeypatch)
    r = client.post('/pos/sale', headers=admin_headers,
                    json={**_body({'type': 'zpay', 'zpay_code': 'Q'}), 'client_request_id': 'req-1'})
    assert r.status_code == 201


def test_charge_exception_marks_error_502(client, admin_headers, db, monkeypatch):
    _zpay(monkeypatch, charge='raise')
    r = client.post('/pos/sale', headers=admin_headers, json=_body({'type': 'zpay', 'zpay_code': 'Q'}))
    assert r.status_code == 502 and '結果不明' in r.get_json()['message']
    assert db['pos_orders'].find_one()['status'] == 'payment_error'


def test_mark_paid_fails_auto_refund(client, admin_headers, db, monkeypatch):
    p = _zpay(monkeypatch)
    from src.models.pos import PosOrder
    monkeypatch.setattr(PosOrder, 'mark_paid', classmethod(lambda cls, sid, txn: False))
    r = client.post('/pos/sale', headers=admin_headers, json=_body({'type': 'zpay', 'zpay_code': 'Q'}))
    assert r.status_code == 500 and '已自動退款' in r.get_json()['message']
    assert p.refunds == [('ZP-1', 120)]
    assert db['pos_orders'].find_one()['status'] == 'payment_error'


def test_idempotent_checkout(client, admin_headers, db):
    body = {**_body({'type': 'cash', 'cash_amount': 200}), 'client_request_id': 'abc'}
    r1 = client.post('/pos/sale', headers=admin_headers, json=body)
    r2 = client.post('/pos/sale', headers=admin_headers, json=body)
    assert r1.status_code == 201 and r2.status_code == 200
    assert r2.get_json()['duplicate'] is True
    assert r2.get_json()['order']['order_no'] == r1.get_json()['order']['order_no']
    assert db['pos_orders'].count_documents({}) == 1


def test_refund_record_failure_marks_refund_error_then_retry(client, admin_headers, db, monkeypatch):
    p = _zpay(monkeypatch)
    sid = client.post('/pos/sale', headers=admin_headers,
                      json=_body({'type': 'zpay', 'zpay_code': 'Q'})).get_json()['order']['_id']
    from src.models.pos import PosOrder
    orig = PosOrder.refund
    monkeypatch.setattr(PosOrder, 'refund', classmethod(lambda cls, *a, **k: (_ for _ in ()).throw(RuntimeError('db down'))))
    r = client.post(f'/pos/sales/{sid}/refund', headers=admin_headers, json={'reason': 'x'})
    assert r.status_code == 500
    assert db['pos_orders'].find_one()['status'] == 'refund_error'   # 第三方已退款，不回 completed
    monkeypatch.setattr(PosOrder, 'refund', orig)
    r = client.post(f'/pos/sales/{sid}/refund', headers=admin_headers, json={'reason': 'x'})
    assert r.status_code == 200
    assert db['pos_orders'].find_one()['status'] == 'refunded'
    assert len(p.refunds) == 1                                        # 補記帳時不再呼叫第三方


def test_legacy_txn_field_still_refunds(client, admin_headers, db, monkeypatch):
    from datetime import datetime
    p = _zpay(monkeypatch)
    oid = db['pos_orders'].insert_one({'order_no': 'OLD-1', 'status': 'completed', 'payment_type': 'zpay',
                                       'linepay_transaction_id': 'OLD-TXN', 'total_amount': 50,
                                       'items': [], 'created_at': datetime.utcnow()}).inserted_id
    r = client.post(f'/pos/sales/{oid}/refund', headers=admin_headers, json={'reason': 'x'})
    assert r.status_code == 200 and p.refunds == [('OLD-TXN', 50)]
