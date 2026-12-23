"""[P14] 未登入 POS 用的唯讀公開菜單 GET /pos/public/menu"""
from tests.unit.helpers import create_menu, create_store


def _setup():
    from src.models.menu import Menu
    sa, sb = create_store(), create_store()
    ma = create_menu(name='A 店菜單', store_id=sa)
    shared = create_menu(name='共用菜單')
    mb = create_menu(name='B 店菜單', store_id=sb)
    og = Menu.add_option_group(ma, {'name': '辣度', 'choices': [{'name': '小辣', 'extra_price': 0}]})
    Menu.add_item(ma, {'name': '麵線', 'price': 70, 'applied_group_ids': [og['_id']]})
    Menu.add_item(ma, {'name': '停售品', 'price': 50, 'status': 0})
    Menu.add_item(mb, {'name': 'B 品項', 'price': 90})
    return sa, sb, ma, shared, mb


def test_no_login_needed_and_only_own_and_shared_menus(client):
    sa, _, ma, shared, mb = _setup()
    r = client.get(f'/pos/public/menu?store={sa}')
    assert r.status_code == 200
    d = r.get_json()['data']
    assert d['store']['_id'] == str(sa)
    ids = {m['_id'] for m in d['menus']}
    assert ids == {ma, shared}                      # 不含 B 店菜單


def test_only_active_items_and_whitelisted_fields(client):
    sa, _, ma, _, _ = _setup()
    menus = client.get(f'/pos/public/menu?store={sa}').get_json()['data']['menus']
    m = next(x for x in menus if x['_id'] == ma)
    assert [i['name'] for i in m['items']] == ['麵線']
    item = m['items'][0]
    assert set(item) <= {'_id', 'name', 'description', 'price', 'category', 'sort_order',
                         'status', 'color', 'applied_groups'}
    assert item['applied_groups'][0]['choices'][0]['name'] == '小辣'


def test_unknown_or_bad_store_404(client):
    assert client.get('/pos/public/menu?store=').status_code == 404
    assert client.get('/pos/public/menu?store=bad').status_code == 404
    assert client.get('/pos/public/menu?store=' + '0' * 24).status_code == 404


def test_public_menu_cached_and_invalidated_on_menu_write(client, admin_headers):
    sa, _, ma, _, _ = _setup()
    first = client.get(f'/pos/public/menu?store={sa}').get_json()['data']
    from src.models.menu import Menu
    Menu.add_item(ma, {'name': '直接寫入', 'price': 10})          # 不經 API：快取仍是舊的
    again = client.get(f'/pos/public/menu?store={sa}').get_json()['data']
    assert again == first
    # 經由菜單 API 寫入會清快取
    assert client.post(f'/menu/{ma}/item', headers=admin_headers,
                       json={'name': '新品', 'price': 20}).status_code in (200, 201)
    names = [i['name'] for m in client.get(f'/pos/public/menu?store={sa}').get_json()['data']['menus']
             if m['_id'] == ma for i in m['items']]
    assert '新品' in names
