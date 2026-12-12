"""顧客掃碼點餐：後端依菜單重新計價（不採用前端送來的價格）。"""
from tests.unit.helpers import create_menu, create_store


def _menu_with_item(store_id=None, price=80):
    from src.models.menu import Menu
    mid = create_menu(store_id=store_id)
    og = Menu.add_option_group(mid, {'name': '份量', 'type': 'single', 'choices': [
        {'name': '小', 'extra_price': 0}, {'name': '大', 'extra_price': 20}]})
    item = Menu.add_item(mid, {'name': '大腸麵線', 'price': price,
                               'applied_group_ids': [og['_id']]})
    return mid, item, og


def _post(client, mid, items):
    return client.post('/customer-order/', json={'table_no': 'A1', 'menu_id': mid, 'items': items})


def test_tampered_price_is_ignored(client, db):
    mid, item, og = _menu_with_item()
    big = og['choices'][1]
    r = _post(client, mid, [{
        'item_id': item['_id'], 'item_name': '改名', 'qty': 2, 'price': 0,
        'customizations': [{'group_id': og['_id'], 'choice_id': big['_id'],
                            'group_name': '份量', 'choice_name': '大', 'extra_price': 0}],
    }])
    assert r.status_code == 201, r.get_json()
    doc = db['customer_orders'].find_one()
    assert doc['total'] == 200                      # (80 + 20) × 2
    assert doc['items'][0]['price'] == 100
    assert doc['items'][0]['item_name'] == '大腸麵線'
    assert doc['items'][0]['customizations'][0]['extra_price'] == 20


def test_customization_matched_by_name_for_old_clients(client, db):
    mid, item, _ = _menu_with_item()
    r = _post(client, mid, [{'item_id': item['_id'], 'qty': 1, 'price': 1,
                             'customizations': [{'group_name': '份量', 'choice_name': '大'}]}])
    assert r.status_code == 201
    assert db['customer_orders'].find_one()['total'] == 100


def test_unknown_item_or_choice_rejected(client, db):
    mid, item, _ = _menu_with_item()
    assert _post(client, mid, [{'item_id': 'nope', 'qty': 1}]).status_code == 400
    r = _post(client, mid, [{'item_id': item['_id'], 'qty': 1,
                             'customizations': [{'group_name': '份量', 'choice_name': '特大'}]}])
    assert r.status_code == 400
    assert db['customer_orders'].count_documents({}) == 0


def test_inactive_item_rejected(client, db):
    from bson import ObjectId
    mid, item, _ = _menu_with_item()
    # mongomock 不支援 Menu.update_item 用的 array_filters，直接改資料
    db['menus'].update_one({'_id': ObjectId(mid), 'items._id': item['_id']},
                           {'$set': {'items.$.status': 0}})
    assert _post(client, mid, [{'item_id': item['_id'], 'qty': 1}]).status_code == 400


def test_bad_qty_rejected(client):
    mid, item, _ = _menu_with_item()
    for qty in (0, -1, 1.5, 1000, True):
        assert _post(client, mid, [{'item_id': item['_id'], 'qty': qty}]).status_code == 400, qty


def test_store_comes_from_menu(client, db):
    sid = create_store()
    mid, item, _ = _menu_with_item(store_id=sid)
    assert _post(client, mid, [{'item_id': item['_id'], 'qty': 1}]).status_code == 201
    assert str(db['customer_orders'].find_one()['store_id']) == str(sid)
