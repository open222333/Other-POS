"""測試資料建立 helper（直接呼叫 model 層）。"""
import itertools

_seq = itertools.count(1)


def create_store(name=None, code=''):
    from src.models.store import Store
    n = next(_seq)
    return Store.create(name=name or f'Store{n}', code=code)


def create_sale(total=100, store_id=None, name='品項', qty=1, cashier='tester', created_at=None):
    """直接寫一筆 POS 銷售單（不經結帳流程）"""
    from datetime import datetime
    from bson import ObjectId
    from src.mongo import get_db
    doc = {
        'order_no': f'POS-T-{next(_seq)}', 'source': 'pos',
        'items': [{'menu_item_id': None, 'product_name': name, 'unit': '份',
                   'quantity': qty, 'unit_price': total / qty, 'subtotal': total}],
        'subtotal': total, 'discount': 0, 'total_amount': total,
        'payment_type': 'cash', 'cash_amount': total, 'card_amount': 0, 'change_amount': 0,
        'cashier': cashier, 'remark': '', 'status': 'completed',
        'created_at': created_at or datetime.utcnow(),
    }
    if store_id:
        doc['store_id'] = ObjectId(str(store_id))
    return str(get_db()['pos_orders'].insert_one(doc).inserted_id)


def create_menu(name=None, store_id=None):
    from src.models.menu import Menu
    n = next(_seq)
    return Menu.create(name=name or f'Menu{n}', store_id=store_id)
