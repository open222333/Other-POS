#!/usr/bin/env python3
"""
POS 測試資料 Seed 腳本（透過 API 建立，需先啟動後端）

用法：
  python scripts/seed.py --admin-pass <首次啟動印出的 admin 密碼>
  python scripts/seed.py --base http://localhost:5000 --admin-pass xxx   # 本機直連 Flask
  python scripts/seed.py --admin-pass xxx --orders 20                     # 另外產生 20 筆 POS 銷售

建立內容：
  - 2 家分店（建店時系統會自動為每家店建一份同名菜單）
  - 每份菜單：分類、客製化選項組（辣度、蒜頭）、品項（麵線類套用選項組）
  - 可選：隨機 POS 銷售紀錄（--orders）
重複執行會再新增一次，不會先清除。
"""
import argparse
import random
import sys

try:
    import requests
except ImportError:
    print('缺少 requests：pip install requests')
    sys.exit(1)


STORES = ['精誠店', '健行店']

CATEGORIES = ['麵線', '小菜', '湯品', '飲料']

OPTION_GROUPS = [
    {'name': '辣度', 'type': 'single', 'required': True, 'choices': [
        {'name': '不辣', 'extra_price': 0, 'is_default': True},
        {'name': '小辣', 'extra_price': 0},
        {'name': '大辣', 'extra_price': 0},
    ]},
    {'name': '蒜頭', 'type': 'single', 'required': False, 'choices': [
        {'name': '蒜頭多', 'extra_price': 0},
        {'name': '蒜頭少', 'extra_price': 0},
        {'name': '不要蒜頭', 'extra_price': 0},
    ]},
]

# (名稱, 售價, 分類, 是否套用客製化)
ITEMS = [
    ('大腸麵線（小）', 65, '麵線', True),
    ('大腸麵線（大）', 80, '麵線', True),
    ('綜合麵線（小）', 75, '麵線', True),
    ('綜合麵線（大）', 90, '麵線', True),
    ('肉圓',          70, '小菜', False),
    ('臭豆腐',        90, '小菜', False),
    ('泡菜',          55, '小菜', False),
    ('綜合湯',        40, '湯品', False),
    ('蘿蔔湯',        40, '湯品', False),
    ('古早味紅茶',    20, '飲料', False),
    ('烏梅汁',        35, '飲料', False),
]


def main():
    ap = argparse.ArgumentParser(description='POS Seed 腳本')
    ap.add_argument('--base', default='http://localhost', help='API base URL')
    ap.add_argument('--admin-user', default='admin')
    ap.add_argument('--admin-pass', required=True, help='admin 密碼（首次啟動時 run.py 印出）')
    ap.add_argument('--orders', type=int, default=0, help='另外產生幾筆隨機 POS 銷售')
    args = ap.parse_args()

    r = requests.post(f'{args.base}/auth/login',
                      json={'username': args.admin_user, 'password': args.admin_pass})
    if r.status_code != 200:
        print(f'登入失敗 [{r.status_code}]：{r.text[:200]}')
        sys.exit(1)
    h = {'Authorization': f"Bearer {r.json()['token']}"}

    def call(method, path, **kw):
        resp = requests.request(method, f'{args.base}{path}', headers=h, **kw)
        if resp.status_code >= 300:
            print(f'  ✗ {method} {path} [{resp.status_code}]：{resp.text[:200]}')
            return None
        return resp.json()

    print('【分店】')
    for name in STORES:
        if call('POST', '/store/', json={'name': name}):
            print(f'  ✓ {name}')

    menus = (call('GET', '/menu/') or {}).get('data', [])
    print(f'【菜單】共 {len(menus)} 份，逐一填入分類、選項組、品項')
    for m in menus:
        mid = m['_id']
        for c in CATEGORIES:
            call('POST', f'/menu/{mid}/category', json={'name': c})
        gids = []
        for og in OPTION_GROUPS:
            res = call('POST', f'/menu/{mid}/option-group', json=og)
            if res:
                gids.append(res['option_group']['_id'])
        for i, (name, price, cat, custom) in enumerate(ITEMS):
            call('POST', f'/menu/{mid}/item', json={
                'name': name, 'price': price, 'category': cat, 'sort_order': i,
                'applied_group_ids': gids if custom else [],
            })
        print(f'  ✓ {m["name"]}：{len(ITEMS)} 個品項')

    if args.orders:
        print(f'【銷售】產生 {args.orders} 筆')
        stores = (call('GET', '/store/') or {}).get('data', [])
        ok = 0
        for _ in range(args.orders):
            picks = random.sample(ITEMS, k=random.randint(1, 3))
            items = [{'product_name': n, 'quantity': random.randint(1, 2), 'unit_price': p}
                     for n, p, _c, _x in picks]
            total = sum(i['quantity'] * i['unit_price'] for i in items)
            body = {'items': items, 'payment': {'type': 'cash', 'cash_amount': total}}
            if stores:
                body['store_id'] = random.choice(stores)['_id']
            if call('POST', '/pos/sale', json=body):
                ok += 1
        print(f'  ✓ 成功 {ok} 筆')

    print('完成')


if __name__ == '__main__':
    main()
