"""[SEC] GET /settings/ 不可外流金鑰與 QR token；全域設定寫入限總部"""
import pytest

from tests.unit.helpers import create_store

SECRETS = {
    'linepay_settings': {'channel_id': 'C1', 'channel_secret': 'LP-SECRET'},
    'zpay_settings': {'merchant_id': 'Z1', 'merchant_secret': 'ZP-SECRET'},
    'invoice_settings': {'merchant_id': 'M1', 'hash_key': 'HK-SECRET', 'hash_iv': 'IV-SECRET'},
    'table_tokens': {'A1': {'token': 'QR-SECRET', 'enabled': True}},
}


@pytest.mark.parametrize('role', ['cashier', 'operator', 'admin', 'super_admin'])
def test_get_settings_never_returns_secrets(client, make_headers, role):
    from src.models.settings import SystemSettings
    sid = create_store()
    for k, v in SECRETS.items():
        SystemSettings.set(k, v)
    SystemSettings.set(f'invoice_settings_{sid}', {'hash_key': 'STORE-SECRET'})
    SystemSettings.set('pos_discount_presets', [{'label': '9折', 'type': 'percent', 'value': 90}])
    r = client.get('/settings/', headers=make_headers(role, store_ids=[sid] if role != 'super_admin' else None))
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    for s in ('SECRET',):
        assert s not in body
    data = r.get_json()['data']
    assert data['pos_discount_presets'][0]['label'] == '9折'      # 一般設定照常可讀
    assert not any(k.startswith(('linepay', 'zpay', 'invoice')) or k == 'table_tokens' for k in data)
