"""多店家隔離（IDOR 修復回歸測試）。

FIXES.md 2026-07-04：
- app/menu/view.py: item/category/option-group 等端點以 store_filter 驗證菜單所有權
"""
import pytest
from bson import ObjectId

from helpers import create_store, create_menu


@pytest.fixture
def two_stores():
    """A/B 兩店各一菜單。"""
    sa, sb = create_store('A店'), create_store('B店')
    return {
        'store_a': sa, 'store_b': sb,
        'menu_a': create_menu(store_id=sa),
        'menu_b': create_menu(store_id=sb),
    }


class TestMenuIsolation:
    def test_get_other_store_menu_404(self, client, make_headers, two_stores):
        h = make_headers('operator', store_ids=[two_stores['store_a']])
        assert client.get(f"/menu/{two_stores['menu_b']}",
                          headers=h).status_code == 404

    def test_put_other_store_menu_404(self, client, make_headers, two_stores):
        h = make_headers('operator', store_ids=[two_stores['store_a']])
        r = client.put(f"/menu/{two_stores['menu_b']}", headers=h,
                       json={'name': 'hacked'})
        assert r.status_code == 404

    def test_delete_other_store_menu_404(self, client, make_headers,
                                         two_stores):
        h = make_headers('admin', store_ids=[two_stores['store_a']])
        r = client.delete(f"/menu/{two_stores['menu_b']}", headers=h)
        assert r.status_code == 404
        from src.models.menu import Menu
        assert Menu.find_by_id(two_stores['menu_b']) is not None

    def test_put_menu_item_of_other_store_404(self, client, make_headers,
                                              two_stores):
        # IDOR 修復端點：PUT /menu/<mid>/item/<item_id>
        h = make_headers('operator', store_ids=[two_stores['store_a']])
        r = client.put(f"/menu/{two_stores['menu_b']}/item/{ObjectId()}",
                       headers=h, json={'name': 'x'})
        assert r.status_code == 404

    def test_delete_menu_item_of_other_store_404(self, client, make_headers,
                                                 two_stores):
        h = make_headers('operator', store_ids=[two_stores['store_a']])
        r = client.delete(f"/menu/{two_stores['menu_b']}/item/{ObjectId()}",
                          headers=h)
        assert r.status_code == 404

    def test_put_option_group_of_other_store_404(self, client, make_headers,
                                                 two_stores):
        h = make_headers('operator', store_ids=[two_stores['store_a']])
        r = client.put(f"/menu/{two_stores['menu_b']}/option-group/{ObjectId()}",
                       headers=h, json={'name': 'x'})
        assert r.status_code == 404

    def test_put_own_store_menu_ok(self, client, make_headers, two_stores):
        h = make_headers('operator', store_ids=[two_stores['store_a']])
        r = client.put(f"/menu/{two_stores['menu_a']}", headers=h,
                       json={'name': '新菜單名'})
        assert r.status_code == 200

    def test_list_menus_only_own_store(self, client, make_headers, two_stores):
        h = make_headers('operator', store_ids=[two_stores['store_a']])
        r = client.get('/menu/', headers=h)
        ids = [m['_id'] for m in r.get_json()['data']]
        assert two_stores['menu_a'] in ids
        assert two_stores['menu_b'] not in ids


class TestPosRefundIsolation:
    """[SEC] POS 退款只能退本店的單"""

    def test_refund_other_store_sale_404_and_unchanged(self, client, make_headers, db):
        from tests.unit.helpers import create_sale, create_store
        sa, sb = create_store(), create_store()
        sale_b = create_sale(total=100, store_id=sb)
        h = make_headers('operator', store_ids=[sa])
        r = client.post(f'/pos/sales/{sale_b}/refund', json={'reason': 'x'}, headers=h)
        assert r.status_code == 404
        from bson import ObjectId
        assert db['pos_orders'].find_one({'_id': ObjectId(sale_b)})['status'] == 'completed'

    def test_refund_own_store_sale_ok(self, client, make_headers, db):
        from tests.unit.helpers import create_sale, create_store
        sa = create_store()
        sale = create_sale(total=100, store_id=sa)
        r = client.post(f'/pos/sales/{sale}/refund', json={'reason': 'x'},
                        headers=make_headers('operator', store_ids=[sa]))
        assert r.status_code == 200

    def test_hq_can_refund_any_store(self, client, make_headers):
        from tests.unit.helpers import create_sale, create_store
        sale = create_sale(total=100, store_id=create_store())
        r = client.post(f'/pos/sales/{sale}/refund', json={'reason': 'x'}, headers=make_headers('admin'))
        assert r.status_code == 200
