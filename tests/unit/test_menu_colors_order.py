"""[P4][P5][P6] 品項／選項組顏色、選項組排序"""
from tests.unit.helpers import create_menu


def test_color_validation():
    from src.models.menu import _clean_color
    assert _clean_color('#FFAA00') == '#ffaa00'
    for bad in ('red', '#fff', 'javascript:x', None, 123, '#12345g'):
        assert _clean_color(bad) == ''


def test_item_and_group_color_saved(db):
    from src.models.menu import Menu
    mid = create_menu()
    og = Menu.add_option_group(mid, {'name': '辣度', 'color': '#EF4444'})
    item = Menu.add_item(mid, {'name': '麵線', 'price': 70, 'color': '#22c55e',
                               'applied_group_ids': [og['_id']]})
    assert item['color'] == '#22c55e' and og['color'] == '#ef4444'
    m = Menu.find_by_id(mid)
    assert m['items'][0]['applied_groups'][0]['color'] == '#ef4444'


def test_reorder_option_groups_api(client, admin_headers, db):
    from src.models.menu import Menu
    mid = create_menu()
    a = Menu.add_option_group(mid, {'name': 'A'})
    b = Menu.add_option_group(mid, {'name': 'B'})
    c = Menu.add_option_group(mid, {'name': 'C'})
    # 品項先勾 A 再勾 C，顯示順序仍依菜單選項組順序
    Menu.add_item(mid, {'name': 'x', 'price': 1, 'applied_group_ids': [c['_id'], a['_id']]})
    r = client.put(f'/menu/{mid}/option-group-order', headers=admin_headers,
                   json={'ids': [c['_id'], a['_id'], b['_id']]})
    assert r.status_code == 200, r.get_json()
    m = Menu.find_by_id(mid)
    assert [g['name'] for g in m['option_groups']] == ['C', 'A', 'B']
    assert [g['name'] for g in m['items'][0]['applied_groups']] == ['C', 'A']


def test_reorder_rejects_mismatch(client, admin_headers):
    from src.models.menu import Menu
    mid = create_menu()
    a = Menu.add_option_group(mid, {'name': 'A'})
    Menu.add_option_group(mid, {'name': 'B'})
    for ids in ([a['_id']], [a['_id'], 'zzz'], 'x'):
        r = client.put(f'/menu/{mid}/option-group-order', headers=admin_headers, json={'ids': ids})
        assert r.status_code == 400, ids


def test_reorder_other_store_menu_404(client, make_headers):
    from src.models.menu import Menu
    from tests.unit.helpers import create_store
    sa, sb = create_store(), create_store()
    mid = create_menu(store_id=sb)
    a = Menu.add_option_group(mid, {'name': 'A'})
    h = make_headers('admin', store_ids=[sa])
    r = client.put(f'/menu/{mid}/option-group-order', headers=h, json={'ids': [a['_id']]})
    assert r.status_code == 404
