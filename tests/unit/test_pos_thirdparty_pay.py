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
    assert db['pos_orders'].find_one()['linepay_transaction_id'] == 'ZP-TXN-1'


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
