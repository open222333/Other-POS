"""
delivery 模組單元測試（POS 版：外送只建立銷售紀錄，不扣庫存）：
- DeliveryMapping（平台品項 → 菜單品項）
- DeliverySettings（店家反查、有效設定合併）
- DeliveryOrder（external_store_id → store_ref 歸屬）
- PosOrder.create_from_delivery（對應解析順序、名稱式/模板回退、銷售歸屬店家）
- webhook 與訂單狀態 API（store 專屬設定生效）
"""
import pytest
from bson import ObjectId

from src.constants import DeliveryOrderStatus
from src.models.delivery import (
    DeliveryOrder, DeliveryMapping, DeliverySettings, DeliveryMappingTemplate,
)
from helpers import create_store, create_menu


# ─────────────────────────────────────────────────────────────
#  共用建料
# ─────────────────────────────────────────────────────────────
@pytest.fixture
def base_env(db):
    """一店 + 一份菜單（一個品項）"""
    from src.models.menu import Menu
    sid = create_store()
    mid = create_menu(name='POS 菜單', store_id=sid)
    item = Menu.add_item(mid, {'name': '珍珠奶茶', 'price': 60})
    return {'sid': sid, 'mid': mid, 'item': item}


def _order_doc(platform='foodpanda', ext_id='I-1', name='珍珠奶茶', qty=3,
               store_ref=None, external_order_no='FP-001'):
    return {
        '_id': str(ObjectId()),
        'platform': platform,
        'external_order_no': external_order_no,
        'store_ref': store_ref,
        'items': [{'external_id': ext_id, 'product_name': name,
                   'quantity': qty, 'unit_price': 60.0}],
        'delivery_fee': 30, 'payment_method': 'online', 'note': '',
    }


# ─────────────────────────────────────────────────────────────
#  DeliveryMapping model
# ─────────────────────────────────────────────────────────────
class TestDeliveryMapping:
    def test_upsert_menu_item(self, base_env):
        item_id = base_env['item']['_id']
        mid = DeliveryMapping.upsert('foodpanda', 'EXT-2',
                                     menu_id=base_env['mid'], menu_item_id=item_id,
                                     menu_item_name='珍珠奶茶')
        rows = DeliveryMapping.find_all(platform='foodpanda')
        assert len(rows) == 1 and rows[0]['_id'] == mid
        assert rows[0]['menu_item_id'] == item_id
        assert rows[0]['menu_id'] == base_env['mid']

    def test_upsert_same_item_updates(self, base_env):
        item_id = base_env['item']['_id']
        DeliveryMapping.upsert('foodpanda', 'EXT-A', menu_id=base_env['mid'], menu_item_id=item_id)
        DeliveryMapping.upsert('foodpanda', 'EXT-B', menu_id=base_env['mid'], menu_item_id=item_id)
        rows = DeliveryMapping.find_all(platform='foodpanda')
        assert len(rows) == 1 and rows[0]['external_product_id'] == 'EXT-B'

    def test_upsert_requires_menu_item(self):
        with pytest.raises(ValueError):
            DeliveryMapping.upsert('foodpanda', 'EXT-X')


# ─────────────────────────────────────────────────────────────
#  DeliverySettings：店家反查與有效設定
# ─────────────────────────────────────────────────────────────
class TestDeliverySettings:
    def test_find_store_by_external(self, base_env):
        sid = base_env['sid']
        DeliverySettings.upsert('foodpanda', store_ref=sid, vendor_code='V-123')
        assert DeliverySettings.find_store_by_external('foodpanda', 'V-123') == sid
        assert DeliverySettings.find_store_by_external('foodpanda', 'nope') is None
        assert DeliverySettings.find_store_by_external('foodpanda', '') is None

    def test_effective_merges_store_over_global(self, base_env):
        sid = base_env['sid']
        DeliverySettings.upsert('foodpanda', auto_confirm=True,
                                mapping_template_id='tpl-global')
        # 店家設定：關掉自動接單、沒設模板 → 模板回退全域
        DeliverySettings.upsert('foodpanda', store_ref=sid, auto_confirm=False,
                                vendor_code='V-1')
        eff = DeliverySettings.effective('foodpanda', store_ref=sid)
        assert eff['vendor_code'] == 'V-1'                  # 店家值
        assert eff['auto_confirm'] is False                # 布林以店家為準
        assert eff['mapping_template_id'] == 'tpl-global'  # 空值回退全域

    def test_effective_without_store_doc_falls_back_global(self, base_env):
        DeliverySettings.upsert('foodpanda', auto_confirm=True)
        eff = DeliverySettings.effective('foodpanda', store_ref=base_env['sid'])
        assert eff['auto_confirm'] is True

    def test_no_warehouse_field(self, base_env):
        DeliverySettings.upsert('foodpanda', default_warehouse_id='whatever')
        assert 'default_warehouse_id' not in DeliverySettings.get('foodpanda')


# ─────────────────────────────────────────────────────────────
#  DeliveryOrder：external_store_id → store_ref
# ─────────────────────────────────────────────────────────────
class TestOrderStoreResolution:
    def test_create_resolves_store_ref(self, base_env):
        sid = base_env['sid']
        DeliverySettings.upsert('foodpanda', store_ref=sid, vendor_code='V-9')
        oid = DeliveryOrder.create_from_normalized({
            'platform': 'foodpanda', 'external_order_id': 'X1',
            'external_store_id': 'V-9', 'items': [],
        })
        order = DeliveryOrder.find_by_id(oid)
        assert order['store_ref'] == sid
        assert order['external_store_id'] == 'V-9'

    def test_create_without_match_leaves_none(self):
        oid = DeliveryOrder.create_from_normalized({
            'platform': 'foodpanda', 'external_order_id': 'X2',
            'external_store_id': 'unknown', 'items': [],
        })
        assert DeliveryOrder.find_by_id(oid)['store_ref'] is None


# ─────────────────────────────────────────────────────────────
#  create_from_delivery：對應解析（不扣庫存）
# ─────────────────────────────────────────────────────────────
class TestCreateFromDelivery:
    def test_menu_item_mapping(self, db, base_env):
        from src.models.pos import PosOrder
        DeliveryMapping.upsert('foodpanda', 'I-1', menu_id=base_env['mid'],
                               menu_item_id=base_env['item']['_id'])
        r = PosOrder.create_from_delivery(_order_doc(qty=3), 'tester',
                                          store_id=base_env['sid'])
        assert r['success'] and not r['skipped_items']
        sale = db['pos_orders'].find_one({'_id': ObjectId(r['sale_id'])})
        assert sale['items'][0]['menu_item_id'] == base_env['item']['_id']
        assert sale['items'][0]['menu_item_name'] == '珍珠奶茶'
        assert sale['total_amount'] == 180          # 不含外送費
        assert str(sale['store_id']) == base_env['sid']
        assert 'warehouse_id' not in sale
        # POS 版沒有庫存資料表
        assert db['inventory'].count_documents({}) == 0
        assert db['stock_movements'].count_documents({}) == 0

    def test_name_mapping_from_settings(self, db, base_env):
        from src.models.pos import PosOrder
        settings = {'item_mappings': [{
            'platform_item_name': '珍珠奶茶',
            'system_items': [{'type': 'menu_item', 'menu_id': base_env['mid'],
                              'menu_item_id': base_env['item']['_id'], 'qty': 1}],
        }]}
        r = PosOrder.create_from_delivery(_order_doc(ext_id='NO-MAP', qty=1), 'tester',
                                          settings=settings)
        assert r['success'] and not r['skipped_items']
        sale = db['pos_orders'].find_one({'_id': ObjectId(r['sale_id'])})
        assert sale['items'][0]['menu_item_id'] == base_env['item']['_id']

    def test_name_mapping_falls_back_to_template(self, db, base_env):
        from src.models.pos import PosOrder
        tid = DeliveryMappingTemplate.create('T1', 'foodpanda', [{
            'platform_item_name': '珍珠奶茶',
            'system_items': [{'type': 'menu_item', 'menu_id': base_env['mid'],
                              'menu_item_id': base_env['item']['_id']}],
        }])
        r = PosOrder.create_from_delivery(
            _order_doc(ext_id='NO-MAP', qty=1), 'tester',
            settings={'item_mappings': [], 'mapping_template_id': tid})
        assert r['success'] and not r['skipped_items']

    def test_legacy_product_template_entry_is_ignored(self, db, base_env):
        """WMS 版模板裡指向產品的對應（無 type）在 POS 版視為無對應"""
        from src.models.pos import PosOrder
        tid = DeliveryMappingTemplate.create('T2', 'foodpanda', [{
            'platform_item_name': '珍珠奶茶',
            'system_items': [{'product_id': str(ObjectId()), 'qty': 4, 'type': 'product'}],
        }])
        r = PosOrder.create_from_delivery(
            _order_doc(ext_id='NO-MAP', qty=1), 'tester',
            settings={'mapping_template_id': tid})
        assert r['success'] and r['skipped_items'] == ['珍珠奶茶']

    def test_no_mapping_records_sale(self, db, base_env):
        from src.models.pos import PosOrder
        r = PosOrder.create_from_delivery(_order_doc(ext_id='NO-MAP', name='神秘品項'), 'tester')
        assert r['success'] and '神秘品項' in r['skipped_items']
        sale = db['pos_orders'].find_one({'_id': ObjectId(r['sale_id'])})
        assert sale['items'][0]['menu_item_id'] is None
        assert sale['items'][0]['product_name'] == '神秘品項'

    def test_deleted_menu_item_reported(self, db, base_env):
        from src.models.menu import Menu
        from src.models.pos import PosOrder
        DeliveryMapping.upsert('foodpanda', 'I-1', menu_id=base_env['mid'],
                               menu_item_id=base_env['item']['_id'])
        Menu.delete_item(base_env['mid'], base_env['item']['_id'])
        r = PosOrder.create_from_delivery(_order_doc(), 'tester')
        assert r['success'] and any('已不存在' in s for s in r['skipped_items'])

    def test_duplicate_returns_existing(self, base_env):
        from src.models.pos import PosOrder
        doc = _order_doc()
        r1 = PosOrder.create_from_delivery(doc, 'tester')
        r2 = PosOrder.create_from_delivery(doc, 'tester')
        assert r2.get('duplicate') and r2['sale_id'] == r1['sale_id']

    def test_void_marks_refunded(self, db, base_env):
        from src.models.pos import PosOrder
        doc = _order_doc()
        r = PosOrder.create_from_delivery(doc, 'tester')
        v = PosOrder.void_delivery_sale(doc['_id'], 'foodpanda', 'tester')
        assert v == {'voided': True, 'sale_id': r['sale_id']}
        assert db['pos_orders'].find_one({'_id': ObjectId(r['sale_id'])})['status'] == 'refunded'
        # 第二次（重複推播）不再作廢
        assert PosOrder.void_delivery_sale(doc['_id'], 'foodpanda', 'tester')['voided'] is False


# ─────────────────────────────────────────────────────────────
#  Webhook / 訂單狀態 API（store 專屬設定生效）
# ─────────────────────────────────────────────────────────────
class _StubClient:
    client_id = 'stub'
    api_key   = 'stub'

    def verify_webhook(self, payload, sig): return True
    def accept_order(self, *a, **k):        return True
    def confirm_order(self, *a, **k):       return True
    def deny_order(self, *a, **k):          return True
    def cancel_order(self, *a, **k):        return True


@pytest.fixture
def stub_clients(monkeypatch):
    stub = _StubClient()
    import app.delivery.views.webhooks as wh
    import app.delivery.views.orders as od
    monkeypatch.setattr(wh, '_get_ubereats_client',  lambda: stub)
    monkeypatch.setattr(wh, '_get_foodpanda_client', lambda: stub)
    monkeypatch.setattr(od, '_get_ubereats_client',  lambda: stub)
    monkeypatch.setattr(od, '_get_foodpanda_client', lambda: stub)
    return stub


class TestDeliveryApi:
    def _fp_payload(self, vendor_code='V-77', code='FP-XYZ'):
        return {
            'event': 'order.placed',
            'order': {
                'code': code,
                'vendor': {'code': vendor_code},
                'status': {'code': 'new'},
                'customer': {'first_name': '王', 'last_name': '小明'},
                'products': [{'id': 'I-1', 'name': '珍珠奶茶',
                              'quantity': 2, 'unit_price': 60}],
                'order_total': {'subtotal': 120, 'delivery_fee': 30,
                                'grand_total': 150},
            },
        }

    def test_webhook_auto_confirm_creates_store_sale(self, db, client, base_env,
                                                     stub_clients):
        """webhook 進單 → 依 vendor code 歸屬店家 → 自動接單 → 銷售單歸屬該店"""
        sid = base_env['sid']
        DeliverySettings.upsert('foodpanda', store_ref=sid, vendor_code='V-77',
                                auto_confirm=True)
        DeliveryMapping.upsert('foodpanda', 'I-1', menu_id=base_env['mid'],
                               menu_item_id=base_env['item']['_id'])

        resp = client.post('/delivery/webhook/foodpanda', json=self._fp_payload())
        assert resp.status_code == 200

        order = DeliveryOrder.find_by_external('foodpanda', 'FP-XYZ')
        assert order['store_ref'] == sid
        assert order['status'] == DeliveryOrderStatus.CONFIRMED
        sale = db['pos_orders'].find_one({'source': 'foodpanda'})
        assert sale and str(sale['store_id']) == sid
        assert sale['items'][0]['menu_item_id'] == base_env['item']['_id']

    def test_webhook_no_auto_confirm_only_saves(self, db, client, base_env,
                                                stub_clients):
        DeliverySettings.upsert('foodpanda', store_ref=base_env['sid'],
                                vendor_code='V-77', auto_confirm=False)
        resp = client.post('/delivery/webhook/foodpanda', json=self._fp_payload())
        assert resp.status_code == 200
        order = DeliveryOrder.find_by_external('foodpanda', 'FP-XYZ')
        assert order['status'] == 'new'
        assert db['pos_orders'].count_documents({}) == 0

    def test_update_status_confirm_then_cancel(self, db, client, base_env,
                                               stub_clients, make_headers):
        """手動接單 → 建銷售（不再需要設定倉庫）；取消 → 銷售作廢"""
        oid = DeliveryOrder.create_from_normalized({
            'platform': 'foodpanda', 'external_order_id': 'M1',
            'items': [{'external_id': 'I-1', 'product_name': '珍珠奶茶',
                       'quantity': 5, 'unit_price': 60}],
        })
        h = make_headers('operator')
        resp = client.put(f'/delivery/orders/{oid}/status', json={'status': 'confirmed'}, headers=h)
        assert resp.status_code == 200 and resp.get_json()['sale_id']
        assert db['pos_orders'].count_documents({'status': 'completed'}) == 1
        resp = client.put(f'/delivery/orders/{oid}/status', json={'status': 'cancelled'}, headers=h)
        assert resp.status_code == 200 and resp.get_json()['voided_sale_id']
        assert db['pos_orders'].count_documents({'status': 'refunded'}) == 1

    def test_create_mapping_api_menu_item(self, client, base_env, make_headers):
        resp = client.post('/delivery/mappings', json={
            'platform': 'foodpanda', 'external_product_id': 'E-9',
            'menu_id': base_env['mid'], 'menu_item_id': base_env['item']['_id'],
            'menu_item_name': '珍珠奶茶',
        }, headers=make_headers('operator'))
        assert resp.status_code == 201

    def test_create_mapping_api_requires_menu_item(self, client, make_headers):
        resp = client.post('/delivery/mappings', json={
            'platform': 'foodpanda', 'external_product_id': 'E-9',
            'product_id': str(ObjectId()),
        }, headers=make_headers('operator'))
        assert resp.status_code == 400

    def test_store_settings_api_accepts_vendor_code(self, client, base_env,
                                                    make_headers):
        sid = base_env['sid']
        resp = client.put(f'/delivery/store/{sid}/settings/foodpanda',
                          json={'enabled': True, 'vendor_code': 'V-55'},
                          headers=make_headers('admin'))
        assert resp.status_code == 200
        assert DeliverySettings.find_store_by_external('foodpanda', 'V-55') == sid


def test_delivery_order_no_sequential_per_platform(db):
    """[D7] 外送單號改為各平台當日連號"""
    from src.models.delivery import _gen_order_no
    a, b = _gen_order_no('ubereats'), _gen_order_no('ubereats')
    f = _gen_order_no('foodpanda')
    assert a.startswith('UBE-') and a.endswith('-0001') and b.endswith('-0002')
    assert f.startswith('FP-') and f.endswith('-0001')
