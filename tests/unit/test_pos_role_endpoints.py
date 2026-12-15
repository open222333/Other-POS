"""收銀員／店長在 POS 需要讀取的資料：自己的店家、發票是否啟用"""
from tests.unit.helpers import create_store


def test_store_mine_cashier_sees_only_own(client, make_headers):
    sa, sb = create_store(name='A 店'), create_store(name='B 店')
    h = make_headers('cashier', store_ids=[sa])
    r = client.get('/store/mine', headers=h)
    assert r.status_code == 200
    assert [s['name'] for s in r.get_json()['data']] == ['A 店']
    assert set(r.get_json()['data'][0]) == {'_id', 'name', 'code'}
    assert client.get('/store/', headers=h).status_code == 403          # 完整清單仍限 admin


def test_store_mine_hq_sees_all(client, make_headers):
    create_store(), create_store()
    r = client.get('/store/mine', headers=make_headers('admin'))
    assert len(r.get_json()['data']) == 2


def test_invoice_pos_flags_for_cashier(client, make_headers):
    from src.models.settings import SystemSettings
    SystemSettings.set('invoice_settings', {'enabled': True, 'auto_issue': True,
                                            'merchant_id': 'M1', 'hash_key': 'secret'})
    h = make_headers('cashier')
    r = client.get('/invoice/pos-flags', headers=h)
    assert r.status_code == 200
    assert r.get_json()['data'] == {'enabled': True, 'auto_issue': True}   # 不含任何代號或金鑰
    assert client.get('/invoice/settings', headers=h).status_code == 403
