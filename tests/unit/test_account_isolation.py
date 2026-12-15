"""[SEC] 使用者／分店／模板管理的店家隔離與防提權；全域設定寫入限總部"""
import pytest
from bson import ObjectId

from tests.unit.helpers import create_store


@pytest.fixture
def setup(make_headers, db):
    from src.models.user_template import UserTemplate
    from src.models.user import User
    sa, sb = create_store(name='A'), create_store(name='B')
    tpl_cashier = UserTemplate.create(name='收銀', role='cashier', description='', pages_enabled={})
    tpl_super = UserTemplate.create(name='超管', role='super_admin', description='', pages_enabled={})
    ua = User.create('ua', 'pw123456', role='cashier', store_ids=[str(sa)])
    ub = User.create('ub', 'pw123456', role='cashier', store_ids=[str(sb)])
    uhq = User.create('uhq', 'pw123456', role='admin', store_ids=[])
    return dict(sa=sa, sb=sb, tpl_cashier=tpl_cashier, tpl_super=tpl_super, ua=ua, ub=ub, uhq=uhq,
                store_admin=make_headers('admin', store_ids=[sa]), hq=make_headers('admin'))


class TestUsers:
    def test_store_admin_lists_only_own_store_users(self, client, setup):
        names = {u['username'] for u in client.get('/user/', headers=setup['store_admin']).get_json()['data']}
        assert 'ua' in names and 'ub' not in names and 'uhq' not in names

    def test_store_admin_cannot_create_hq_or_other_store_user(self, client, setup):
        h, t = setup['store_admin'], setup['tpl_cashier']
        for sids in ([], [str(setup['sb'])], [str(setup['sa']), str(setup['sb'])]):
            r = client.post('/user/', headers=h, json={'username': f'x{len(sids)}', 'password': 'pw123456',
                                                       'template_id': t, 'store_ids': sids})
            assert r.status_code == 403, sids
        r = client.post('/user/', headers=h, json={'username': 'ok1', 'password': 'pw123456',
                                                   'template_id': t, 'store_ids': [str(setup['sa'])]})
        assert r.status_code == 201

    def test_cannot_create_super_admin_via_template(self, client, setup):
        for h in (setup['store_admin'], setup['hq']):
            r = client.post('/user/', headers=h, json={'username': 'evil', 'password': 'pw123456',
                                                       'template_id': setup['tpl_super'],
                                                       'store_ids': [str(setup['sa'])]})
            assert r.status_code == 403

    def test_store_admin_cannot_touch_other_store_user(self, client, setup):
        h = setup['store_admin']
        assert client.put(f"/user/{setup['ub']}", headers=h, json={'password': 'newpass1'}).status_code == 404
        assert client.delete(f"/user/{setup['ub']}", headers=h).status_code == 404
        assert client.put(f"/user/{setup['uhq']}", headers=h, json={'password': 'newpass1'}).status_code == 404

    def test_store_admin_cannot_unbind_store_to_make_hq(self, client, setup):
        r = client.put(f"/user/{setup['ua']}", headers=setup['store_admin'], json={'store_ids': []})
        assert r.status_code == 403

    def test_hq_can_manage_all(self, client, setup):
        assert client.put(f"/user/{setup['ub']}", headers=setup['hq'], json={'password': 'newpass1'}).status_code == 200


class TestTemplatesAndStores:
    def test_template_writes_hq_only(self, client, setup):
        h = setup['store_admin']
        assert client.post('/user/templates/', headers=h, json={'name': 't', 'role': 'viewer'}).status_code == 403
        assert client.put(f"/user/templates/{setup['tpl_cashier']}", headers=h, json={'role': 'admin'}).status_code == 403
        assert client.get('/user/templates/', headers=h).status_code == 200      # 建帳號時要選模板

    def test_hq_admin_cannot_create_super_admin_template(self, client, setup):
        r = client.post('/user/templates/', headers=setup['hq'], json={'name': 't', 'role': 'super_admin'})
        assert r.status_code == 403

    def test_store_crud_hq_only_and_list_scoped(self, client, setup):
        h = setup['store_admin']
        assert client.post('/store/', headers=h, json={'name': 'C'}).status_code == 403
        assert client.put(f"/store/{setup['sa']}", headers=h, json={'name': 'A2'}).status_code == 403
        assert client.delete(f"/store/{setup['sb']}", headers=h).status_code == 403
        assert [s['name'] for s in client.get('/store/', headers=h).get_json()['data']] == ['A']
        assert client.get(f"/store/{setup['sb']}", headers=h).status_code == 404

    def test_store_users_role_whitelist_and_scope(self, client, setup, make_headers):
        h = setup['store_admin']
        r = client.post(f"/store/{setup['sa']}/users", headers=h,
                        json={'username': 'sx', 'password': 'pw123456', 'role': 'super_admin'})
        assert r.status_code == 403
        r = client.post(f"/store/{setup['sb']}/users", headers=h,
                        json={'username': 'sy', 'password': 'pw123456', 'role': 'cashier'})
        assert r.status_code == 404
        assert client.get(f"/store/{setup['sb']}/users", headers=h).status_code == 404
        r = client.post(f"/store/{setup['sa']}/users", headers=h,
                        json={'username': 'sz', 'password': 'pw123456', 'role': 'cashier'})
        assert r.status_code == 201
        # operator 不能建立 admin
        op = make_headers('admin', store_ids=[setup['sa']])
        assert client.post(f"/store/{setup['sa']}/users", headers=op,
                           json={'username': 'bogus', 'password': 'pw123456', 'role': 'nope'}).status_code == 403


class TestGlobalSettingsHqOnly:
    @pytest.mark.parametrize('method,url,body', [
        ('put', '/settings/', {'pos_discount_presets': []}),
        ('put', '/pos/payment-methods', {'methods': []}),
        ('put', '/pos/linepay-settings', {'enabled': False}),
        ('put', '/pos/zpay-settings', {'enabled': False}),
        ('get', '/customer-order/tokens', None),
        ('post', '/customer-order/tokens/refresh', {}),
        ('put', '/customer-order/tokens/tables', {'tables': []}),
    ])
    def test_store_admin_forbidden(self, client, setup, method, url, body):
        r = getattr(client, method)(url, headers=setup['store_admin'], json=body)
        assert r.status_code == 403, (url, r.get_json())

    def test_hq_can_write_settings(self, client, setup):
        r = client.put('/settings/', headers=setup['hq'], json={'pos_discount_presets': []})
        assert r.status_code == 200
