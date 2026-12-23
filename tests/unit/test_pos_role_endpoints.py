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


def test_pos_flags_store_setting_overrides_global(client, make_headers):
    """店家層級發票設定啟用時，POS 旗標以店家為準（與實際開立相同）"""
    from src.models.settings import SystemSettings
    sa = create_store(name='A 店')
    SystemSettings.set('invoice_settings', {'enabled': False, 'auto_issue': False})
    SystemSettings.set(f'invoice_settings_{sa}', {'enabled': True, 'auto_issue': True, 'merchant_id': 'S1'})
    h = make_headers('cashier', store_ids=[sa])
    assert client.get('/invoice/pos-flags', headers=h).get_json()['data'] == {'enabled': False, 'auto_issue': False}
    r = client.get(f'/invoice/pos-flags?store_id={sa}', headers=h)
    assert r.get_json()['data'] == {'enabled': True, 'auto_issue': True}


def test_pos_flags_other_store_404(client, make_headers):
    sa, sb = create_store(name='A 店'), create_store(name='B 店')
    h = make_headers('cashier', store_ids=[sa])
    assert client.get(f'/invoice/pos-flags?store_id={sb}', headers=h).status_code == 404


def test_pos_bootstrap_cashier(client, make_headers, db):
    from src.models.menu import Menu
    from src.models.settings import SystemSettings
    sa, sb = create_store(name='A 店'), create_store(name='B 店')
    db['menus'].delete_many({})
    ma = Menu.create(name='A 菜單', store_id=sa)
    Menu.create(name='B 菜單', store_id=sb)
    SystemSettings.set('pos_discount_presets', [10, 20])
    SystemSettings.set('invoice_settings', {'enabled': True, 'auto_issue': False,
                                            'merchant_id': 'M', 'hash_key': 'K', 'hash_iv': 'V'})
    h = make_headers('cashier', store_ids=[sa])
    r = client.get(f'/pos/bootstrap?store_id={sa}', headers=h)
    assert r.status_code == 200
    d = r.get_json()['data']
    assert [m['name'] for m in d['menus']] == ['A 菜單']
    assert d['discount_presets'] == [10, 20]
    assert d['invoice'] == {'enabled': True, 'auto_issue': False}
    assert d['payment_methods']
    body = r.get_data(as_text=True)
    assert 'hash_key' not in body and '"K"' not in body
    assert client.get(f'/pos/bootstrap?store_id={sb}', headers=h).status_code == 404


def test_pos_bootstrap_idle_lock_minutes(client, make_headers, admin_headers):
    h = make_headers('cashier')
    assert client.get('/pos/bootstrap', headers=h).get_json()['data']['idle_lock_minutes'] == 10   # 預設
    assert client.put('/settings/', headers=admin_headers, json={'pos_idle_lock_minutes': 3}).status_code == 200
    assert client.get('/pos/bootstrap', headers=h).get_json()['data']['idle_lock_minutes'] == 3
    assert client.put('/settings/', headers=admin_headers, json={'pos_idle_lock_minutes': 'x'}).status_code == 400
    client.put('/settings/', headers=admin_headers, json={'pos_idle_lock_minutes': 0})
    assert client.get('/pos/bootstrap', headers=h).get_json()['data']['idle_lock_minutes'] == 0


def test_store_mine_super_admin_and_multi_store(client, make_headers):
    sa, sb, sc = create_store(name='A'), create_store(name='B'), create_store(name='C')
    r = client.get('/store/mine', headers=make_headers('operator', store_ids=[sa, sc]))
    assert sorted(s['name'] for s in r.get_json()['data']) == ['A', 'C']
    assert len(client.get('/store/mine', headers=make_headers('super_admin', store_ids=[sa])).get_json()['data']) == 3
