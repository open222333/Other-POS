# [REFACTOR] pydantic 驗證層測試：確認畸形輸入回 400（原本部分情境會 500）
import pytest


class TestSchemaBase:
    def test_object_id_lenient(self):
        from src.schemas.base import _check_object_id_lenient
        assert _check_object_id_lenient('') == ''
        assert _check_object_id_lenient(None) is None
        assert _check_object_id_lenient('0' * 24) == '0' * 24
        with pytest.raises(ValueError):
            _check_object_id_lenient('not-an-oid')

    def test_validate_payload_error_shape(self, app):
        from src.schemas.base import validate_payload
        from src.schemas.domain import PosCheckout
        with app.app_context():
            model, err = validate_payload(PosCheckout, {'discount': 'abc'})
            assert model is None
            resp, code = err
            assert code == 400
            body = resp.get_json()
            assert body['success'] is False
            assert body['errors'] and body['errors'][0]['field'] == 'discount'


class TestCustomerOrderValidation:
    def test_non_numeric_price_returns_400_not_500(self, client):
        # 原本 float('abc') 會拋 ValueError → 500
        r = client.post('/customer-order/', json={
            'table_no': 'T1',
            'items': [{'item_name': 'A', 'qty': 1, 'price': 'abc'}],
        })
        assert r.status_code == 400
        assert r.get_json()['success'] is False

    def test_valid_order_still_works(self, client):
        from tests.unit.helpers import create_menu
        from src.models.menu import Menu
        mid = create_menu()
        item = Menu.add_item(mid, {'name': 'A', 'price': 50})
        r = client.post('/customer-order/', json={
            'table_no': 'T1', 'menu_id': mid,
            'items': [{'item_id': item['_id'], 'item_name': 'A', 'qty': 1, 'price': 50}],
        })
        assert r.status_code in (200, 201)


def _sale(**over):
    body = {'items': [{'product_name': '大腸麵線', 'quantity': 2, 'unit_price': 75}],
            'payment': {'type': 'cash', 'cash_amount': 200}}
    body.update(over)
    return body


class TestPosCheckoutValidation:
    """[POS] 結帳不再需要倉庫；品項資料不完整時回 400 而非 500"""

    def test_valid_sale_without_warehouse_201(self, client, admin_headers, db):
        r = client.post('/pos/sale', json=_sale(), headers=admin_headers)
        assert r.status_code == 201, r.get_json()
        order = r.get_json()['order']
        assert order['total_amount'] == 150 and order['change_amount'] == 50
        assert 'warehouse_id' not in db['pos_orders'].find_one()

    def test_string_quantity_400(self, client, admin_headers):
        r = client.post('/pos/sale', headers=admin_headers, json=_sale(
            items=[{'product_name': 'A', 'quantity': 'many', 'unit_price': 10}]))
        assert r.status_code == 400

    def test_missing_name_400(self, client, admin_headers):
        r = client.post('/pos/sale', headers=admin_headers, json=_sale(
            items=[{'quantity': 1, 'unit_price': 10}]))
        assert r.status_code == 400

    def test_missing_price_400(self, client, admin_headers):
        r = client.post('/pos/sale', headers=admin_headers, json=_sale(
            items=[{'product_name': 'A', 'quantity': 1}]))
        assert r.status_code == 400

    def test_negative_price_or_zero_qty_400(self, client, admin_headers):
        for it in ({'product_name': 'A', 'quantity': 1, 'unit_price': -1},
                   {'product_name': 'A', 'quantity': 0, 'unit_price': 10}):
            r = client.post('/pos/sale', headers=admin_headers, json=_sale(items=[it]))
            assert r.status_code == 400, it

    def test_discount_over_subtotal_400(self, client, admin_headers, db):
        r = client.post('/pos/sale', headers=admin_headers, json=_sale(discount=151))
        assert r.status_code == 400
        assert db['pos_orders'].count_documents({}) == 0

    def test_cash_not_enough_400(self, client, admin_headers):
        r = client.post('/pos/sale', headers=admin_headers,
                        json=_sale(payment={'type': 'cash', 'cash_amount': 100}))
        assert r.status_code == 400

    def test_bad_store_id_400(self, client, admin_headers):
        r = client.post('/pos/sale', headers=admin_headers, json=_sale(store_id='bad-oid'))
        assert r.status_code == 400

    def test_refund_marks_refunded(self, client, admin_headers, db):
        sid = client.post('/pos/sale', json=_sale(), headers=admin_headers).get_json()['order']['_id']
        r = client.post(f'/pos/sales/{sid}/refund', json={'reason': '客訴'}, headers=admin_headers)
        assert r.status_code == 200
        assert db['pos_orders'].find_one()['status'] == 'refunded'
