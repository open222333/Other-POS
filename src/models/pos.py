from datetime import datetime
from bson import ObjectId
from bson.errors import InvalidId
from src.mongo import get_db
# [REFACTOR] 狀態字串改由 src/constants.py 統一管理
from src.constants import PosOrderStatus, OrderType
from src.timeutil import local_today_str, TZ_NAME


def _to_object_id(value, field_name: str):
    """
    Convert *value* to ObjectId, raising ValueError with a clear message on
    failure.  Treats None, empty string, and the literal string 'None' all as
    absent (returns None).
    """
    if value is None or value == '' or value == 'None':
        return None
    try:
        return ObjectId(value)
    except (InvalidId, TypeError):
        raise ValueError(f'{field_name} 格式無效: {value!r}')


def _gen_order_no() -> str:
    """POS-YYYYMMDD-NNNN：台灣日期＋當日連號（counters 原子遞增，不會重複，利於對帳）"""
    d = local_today_str()
    counter = get_db()['counters'].find_one_and_update(
        {'_id': f'pos_order_{d}'},
        {'$inc': {'seq': 1}},
        upsert=True,
        return_document=True,
    )
    return f"POS-{d}-{counter['seq']:04d}"


def _fmt(doc) -> dict:
    if doc is None:
        return None
    d = {k: v for k, v in doc.items() if k != '_id'}
    d['_id'] = str(doc['_id'])
    for key in ('warehouse_id', 'store_id'):   # warehouse_id：自 WMS 遷移的舊銷售單才有
        if key in d and d[key]:
            d[key] = str(d[key])
    for key in ('created_at', 'refunded_at'):
        if key in d and d[key]:
            d[key] = d[key].isoformat() + 'Z'
    # 確保 source 欄位存在（舊資料向下相容）
    d.setdefault('source', 'pos')
    # 第三方交易號：舊資料存在 linepay_transaction_id（全支付也用這個欄位，名稱誤導）
    legacy_txn = d.pop('linepay_transaction_id', '')
    if not d.get('provider_txn_id'):
        d['provider_txn_id'] = legacy_txn or ''
    # 序列化 items 內的 ObjectId（product_id 只出現在自 WMS 遷移的舊銷售單）
    for item in d.get('items', []):
        if item.get('product_id') is not None:
            item['product_id'] = str(item['product_id'])
    return d


class PosOrder:
    COLLECTION = 'pos_orders'

    @classmethod
    def _col(cls):
        return get_db()[cls.COLLECTION]

    @classmethod
    def find_all(cls, date_from: datetime = None, date_to: datetime = None,
                 cashier: str = None, status: str = None, source: str = None,
                 limit: int = 200, store_filter: dict = None, offset: int = 0) -> list:
        q = cls._build_query(date_from, date_to, cashier, status, source, store_filter)
        # [U3] offset 分頁；_id 作次排序確保同一時間的資料翻頁時順序穩定
        docs = cls._col().find(q).sort([('created_at', -1), ('_id', -1)]).skip(max(0, offset)).limit(limit)
        return [_fmt(d) for d in docs]

    # [OPT-MEM] 匯出只需要的欄位；items 只取 quantity（計算 items_count 用），
    # 不帶完整品項明細與客製化選項，每筆文件體積大幅縮小。
    _EXPORT_PROJECTION = {
        'order_no': 1, 'source': 1, 'cashier': 1,
        'items.quantity': 1, 'subtotal': 1, 'discount': 1, 'total_amount': 1,
        'payment_type': 1, 'cash_amount': 1, 'change_amount': 1,
        'status': 1, 'remark': 1, 'created_at': 1, 'order_type': 1,
    }

    @classmethod
    def iter_export(cls, date_from: datetime = None, date_to: datetime = None,
                    cashier: str = None, status: str = None, source: str = None,
                    store_filter: dict = None, batch_size: int = 500):
        """
        [OPT-MEM] 匯出用：逐筆讀取 cursor（每批 batch_size 筆），無筆數上限。
        原本 find_all(limit=0) 會把整個查詢結果（含完整 items）一次轉成 list，
        記憶體用量隨銷售筆數線性成長，多年資料一次匯出可能讓 worker OOM。
        """
        q = cls._build_query(date_from, date_to, cashier, status, source, store_filter)
        cursor = cls._col().find(q, cls._EXPORT_PROJECTION) \
                           .sort('created_at', -1).batch_size(batch_size)
        return (_fmt(d) for d in cursor)

    @staticmethod
    def _build_query(date_from: datetime = None, date_to: datetime = None,
                     cashier: str = None, status: str = None, source: str = None,
                     store_filter: dict = None) -> dict:
        q = dict(store_filter or {})
        if date_from or date_to:
            q['created_at'] = {}
            if date_from:
                q['created_at']['$gte'] = date_from
            if date_to:
                q['created_at']['$lte'] = date_to
        if cashier:
            q['cashier'] = cashier
        if status:
            q['status'] = status
        if source == 'pos':
            # 僅 POS 現場：source 為 'pos' 或欄位不存在（舊資料）
            q['$or'] = [{'source': 'pos'}, {'source': {'$exists': False}}]
        elif source:
            q['source'] = source
        return q

    # [OPT] 銷售報表改用 MongoDB aggregation 統計，取代撈全部訂單再 Python groupby
    @classmethod
    def summary(cls, date_from: datetime, date_to: datetime,
                granularity: str = 'day', status: str = PosOrderStatus.COMPLETED,
                store_filter: dict = None) -> dict:
        """
        以 aggregation 統計期間內訂單。
        granularity: 'day' → 依日分組（YYYY-MM-DD）；'month' → 依月分組（YYYY-MM）
        回傳 {'total_orders', 'total_amount', 'total_discount', 'cash_total',
              'card_total', 'breakdown': [{'period','orders','amount','discount'}]}
        """
        match = dict(store_filter or {})
        match['created_at'] = {'$gte': date_from, '$lte': date_to}
        if status:
            match['status'] = status
        fmt = '%Y-%m' if granularity == 'month' else '%Y-%m-%d'
        pipeline = [
            {'$match': match},
            {'$group': {
                # 以台灣時間分日（created_at 存 UTC）
                '_id': {'$dateToString': {'format': fmt, 'date': '$created_at',
                                          'timezone': TZ_NAME, 'onNull': ''}},
                'orders':   {'$sum': 1},
                'amount':   {'$sum': {'$ifNull': ['$total_amount', 0]}},
                'discount': {'$sum': {'$ifNull': ['$discount', 0]}},
                # 現金收入＝收現金額－找零（cash_amount 是顧客遞出的金額，含找零）
                'cash':     {'$sum': {'$cond': [
                    {'$in': ['$payment_type', ['cash', 'mixed']]},
                    {'$subtract': [{'$ifNull': ['$cash_amount', 0]},
                                   {'$ifNull': ['$change_amount', 0]}]}, 0]}},
                'card':     {'$sum': {'$cond': [
                    {'$in': ['$payment_type', ['card', 'mixed']]},
                    {'$ifNull': ['$card_amount', 0]}, 0]}},
            }},
            {'$sort': {'_id': 1}},
        ]
        groups = list(cls._col().aggregate(pipeline))
        return {
            'total_orders':   sum(g['orders']   for g in groups),
            'total_amount':   round(sum(g['amount']   for g in groups), 2),
            'total_discount': round(sum(g['discount'] for g in groups), 2),
            'cash_total':     round(sum(g['cash']     for g in groups), 2),
            'card_total':     round(sum(g['card']     for g in groups), 2),
            'breakdown': [
                {'period':   g['_id'],
                 'orders':   g['orders'],
                 'amount':   round(g['amount'],   2),
                 'discount': round(g['discount'], 2)}
                for g in groups
            ],
        }

    # 品項名稱：外送單未對應到菜單時 menu_item_name 為空字串（非缺欄位），退回平台品名（儀表板共用）
    ITEM_NAME_EXPR = {'$cond': [{'$in': [{'$ifNull': ['$items.menu_item_name', '']}, ['']]},
                                '$items.product_name', '$items.menu_item_name']}

    @classmethod
    def top_items_pipeline(cls, top_n: int) -> list:
        """品項排行（依數量）：$unwind items → 依品名彙總；金額為品項小計（未扣整單折扣）"""
        return [
            {'$unwind': '$items'},
            {'$group': {'_id': cls.ITEM_NAME_EXPR,
                        'quantity': {'$sum': {'$ifNull': ['$items.quantity', 0]}},
                        'amount':   {'$sum': {'$ifNull': ['$items.subtotal', 0]}}}},
            {'$sort': {'quantity': -1, 'amount': -1}},
            {'$limit': top_n},
        ]

    @classmethod
    def breakdown(cls, date_from: datetime, date_to: datetime,
                  status: str = PosOrderStatus.COMPLETED, store_filter: dict = None,
                  top_n: int = 20) -> dict:
        """
        [P10][P11] 期間內：每小時營業額（台灣時間 0–23 時）、品項銷售排行、訂單類型分布、付款方式分布。
        一次 $facet 掃描（原本分三次 aggregation，年報表要掃三次整年資料）。
        回傳 {'hourly': [{hour, orders, amount}]×24, 'top_items': [{name, quantity, amount}],
              'by_order_type': [{order_type, label, orders, amount}],
              'by_payment': [{payment_type, orders, amount}]}
        """
        match = dict(store_filter or {})
        match['created_at'] = {'$gte': date_from, '$lte': date_to}
        if status:
            match['status'] = status
        res = next(cls._col().aggregate([
            {'$match': match},
            {'$facet': {
                'hourly': [
                    {'$group': {'_id': {'$hour': {'date': '$created_at', 'timezone': TZ_NAME}},
                                'orders': {'$sum': 1},
                                'amount': {'$sum': {'$ifNull': ['$total_amount', 0]}}}},
                ],
                'top_items': cls.top_items_pipeline(top_n),
                'by_type': [
                    {'$group': {'_id': {'$ifNull': ['$order_type', '']},
                                'orders': {'$sum': 1},
                                'amount': {'$sum': {'$ifNull': ['$total_amount', 0]}}}},
                    {'$sort': {'amount': -1}},
                ],
                'by_payment': [
                    {'$group': {'_id': {'$ifNull': ['$payment_type', '']},
                                'orders': {'$sum': 1},
                                'amount': {'$sum': {'$ifNull': ['$total_amount', 0]}}}},
                    {'$sort': {'amount': -1}},
                ],
            }},
        ]), {})

        hours = {h: {'hour': h, 'orders': 0, 'amount': 0.0} for h in range(24)}
        for g in res.get('hourly', []):
            if g['_id'] in hours:
                hours[g['_id']].update(orders=g['orders'], amount=round(g['amount'], 2))
        top_items = [{'name': g['_id'] or '（未命名）', 'quantity': g['quantity'],
                      'amount': round(g['amount'], 2)} for g in res.get('top_items', [])]
        by_type = [{'order_type': g['_id'], 'label': OrderType.LABELS.get(g['_id'], '未分類'),
                    'orders': g['orders'], 'amount': round(g['amount'], 2)} for g in res.get('by_type', [])]
        by_payment = [{'payment_type': g['_id'] or 'unknown', 'orders': g['orders'],
                       'amount': round(g['amount'], 2)} for g in res.get('by_payment', [])]
        return {'hourly': list(hours.values()), 'top_items': top_items,
                'by_order_type': by_type, 'by_payment': by_payment}

    @classmethod
    def find_by_id(cls, sid: str, store_filter: dict = None) -> dict:
        try:
            q = {'_id': ObjectId(sid)}
            if store_filter:
                q.update(store_filter)
            return _fmt(cls._col().find_one(q))
        except Exception:
            return None

    @classmethod
    def create_sale(cls, items: list, payment: dict, discount: float, cashier: str,
                    remark: str = '', store_id: str = None, order_type: str = None,
                    status: str = PosOrderStatus.COMPLETED, client_request_id: str = None) -> dict:
        """
        建立 POS 現場銷售單（POS 版：不扣庫存，也不會因庫存擋下結帳）。
        items: [{menu_item_id?, product_name, unit?, quantity, unit_price, customizations_selected?}]
               product_name 為品項名稱（欄位名沿用 WMS 版，發票、報表、前端皆讀此欄）
        payment: {type: cash|card|mixed|linepay|zpay|..., cash_amount, card_amount}
        status: 第三方支付先以 pending 建單，扣款成功再 mark_paid
        client_request_id: 前端每次結帳產生的冪等鍵（partial 唯一索引；重送時由 service 回傳既有單）
        回傳 {'success': bool, 'order': dict|None, 'error': str}
        重複的 client_request_id 會丟 pymongo DuplicateKeyError（由呼叫端處理）
        """
        now = datetime.utcnow()

        # ── 計算金額 ────────────────────────────────────
        subtotal = sum(i['quantity'] * i['unit_price'] for i in items)
        total    = round(subtotal - discount, 2)
        pay_type = payment.get('type', 'cash')
        cash_amt = float(payment.get('cash_amount', 0))
        card_amt = float(payment.get('card_amount', 0))
        change   = round(cash_amt - total, 2) if cash_amt > 0 else 0

        order_doc = {
            'order_no':      _gen_order_no(),
            'items': [{
                'menu_item_id':            i.get('menu_item_id') or None,
                'product_name':            i['product_name'],
                'unit':                    i.get('unit', '份'),
                'quantity':                i['quantity'],
                'unit_price':              i['unit_price'],
                'subtotal':                round(i['quantity'] * i['unit_price'], 2),
                'customizations_selected': i.get('customizations_selected', []),
            } for i in items],
            'subtotal':      round(subtotal, 2),
            'discount':      round(discount, 2),
            'total_amount':  total,
            'payment_type':           pay_type,
            'cash_amount':            cash_amt,
            'card_amount':            card_amt,
            'change_amount':          max(change, 0),
            'provider_txn_id':        str(payment.get('provider_txn_id', '')),
            'cashier':                cashier,
            'remark':                 remark,
            'status':                 status,
            'created_at':             now,
        }
        if client_request_id:
            order_doc['client_request_id'] = client_request_id
        if order_type:
            order_doc['order_type'] = order_type   # [P11]
        if store_id:
            sid_obj = _to_object_id(store_id, 'store_id')
            if sid_obj is None:
                raise ValueError(f'store_id 格式無效: {store_id!r}')
            order_doc['store_id'] = sid_obj
        sid = str(cls._col().insert_one(order_doc).inserted_id)

        order_doc['_id'] = sid
        order_doc['created_at'] = now.isoformat() + 'Z'
        if 'store_id' in order_doc:
            order_doc['store_id'] = str(order_doc['store_id'])
        return {'success': True, 'order': order_doc}

    @classmethod
    def find_by_request_id(cls, client_request_id: str) -> dict:
        return _fmt(cls._col().find_one({'client_request_id': client_request_id}))

    @classmethod
    def mark_paid(cls, sid: str, provider_txn_id: str) -> bool:
        """pending → completed（第三方扣款成功）"""
        r = cls._col().update_one(
            {'_id': ObjectId(sid), 'status': PosOrderStatus.PENDING},
            {'$set': {'status': PosOrderStatus.COMPLETED, 'provider_txn_id': provider_txn_id,
                      'paid_at': datetime.utcnow()}})
        return r.modified_count == 1

    @classmethod
    def mark_payment_issue(cls, sid: str, status: str, message: str) -> None:
        """pending → payment_failed／payment_error。
        移除 client_request_id：付款失敗後收銀員重新結帳會產生新的冪等鍵，舊鍵移到 failed_request_id 留存"""
        doc = cls._col().find_one({'_id': ObjectId(sid)}, {'client_request_id': 1}) or {}
        upd = {'$set': {'status': status, 'payment_error': message, 'updated_at': datetime.utcnow()}}
        if doc.get('client_request_id'):
            upd['$set']['failed_request_id'] = doc['client_request_id']
            upd['$unset'] = {'client_request_id': ''}
        cls._col().update_one({'_id': ObjectId(sid), 'status': PosOrderStatus.PENDING}, upd)

    @classmethod
    def create_from_delivery(cls, delivery_order: dict, operator: str,
                             settings: dict = None, store_id: str = None) -> dict:
        """
        從外送訂單建立銷售紀錄（POS 版：不扣庫存）。品項對應只用來把平台品名換成菜單品項：
        1. delivery_mappings（platform + external_id → menu_item_id）
        2. 名稱式對應：settings.item_mappings（店家/全域），空則回退 mapping_template
           （system_items 只認 {type:'menu_item', menu_id, menu_item_id}）
        3. 無對應 → 照平台原品名記錄，列入 skipped_items 供提示
        回傳 {'success': bool, 'sale_id': str, 'skipped_items': list, 'error': str}
        """
        from src.models.menu import Menu

        # 防止重複建立
        platform = delivery_order.get('platform', '')
        del_oid  = delivery_order.get('_id', '')
        existing = cls._col().find_one(
            {'delivery_order_id': del_oid, 'source': platform}
        )
        if existing:
            return {'success': True, 'sale_id': str(existing['_id']),
                    'duplicate': True}

        db  = get_db()
        now = datetime.utcnow()

        # ── 批次查詢品項對應（避免 N+1）──────────────────
        raw_items = delivery_order.get('items', [])
        ext_ids = [str(ri.get('external_id', '')) for ri in raw_items if ri.get('external_id')]
        mapping_map = {
            m['external_product_id']: m
            for m in db['delivery_mappings'].find(
                {'platform': platform, 'external_product_id': {'$in': ext_ids}})
        } if ext_ids else {}

        # ── 名稱式對應表（店家/全域 item_mappings，空則回退模板）────
        name_map = {}
        s = settings or {}
        raw_name_mappings = s.get('item_mappings') or []
        if not raw_name_mappings and s.get('mapping_template_id'):
            from src.models.delivery import DeliveryMappingTemplate
            tpl = DeliveryMappingTemplate.find_by_id(s['mapping_template_id'])
            raw_name_mappings = (tpl or {}).get('items', [])
        for nm in raw_name_mappings:
            nm_key = (nm.get('platform_item_name') or '').strip().lower()
            if nm_key:
                name_map[nm_key] = nm.get('system_items', [])

        sale_items, skipped = [], []
        for ri in raw_items:
            ext_id  = str(ri.get('external_id', ''))
            qty     = int(ri.get('quantity', 1))
            mapping = mapping_map.get(ext_id) if ext_id else None
            sale_item = {
                'menu_item_id':   None,
                'menu_item_name': '',
                'product_name':   ri.get('product_name', ''),
                'unit':           '份',
                'quantity':       qty,
                'unit_price':     float(ri.get('unit_price', 0)),
                'has_mapping':    False,
            }
            target = None
            if mapping and mapping.get('menu_item_id'):
                target = (mapping.get('menu_id'), mapping['menu_item_id'])
            else:
                for si in name_map.get((ri.get('product_name') or '').strip().lower(), []):
                    if si.get('menu_item_id') and si.get('type', 'menu_item') == 'menu_item':
                        target = (si.get('menu_id'), si['menu_item_id'])
                        break
            mi = Menu.find_item(target[0], target[1]) if target else None
            if mi:
                sale_item.update({'menu_item_id': str(target[1]),
                                  'menu_item_name': mi.get('name', ''),
                                  'has_mapping': True})
            elif target:
                skipped.append(f"{sale_item['product_name']}（菜單品項已不存在）")
            else:
                skipped.append(sale_item['product_name'] or ext_id)
            sale_items.append(sale_item)

        # ── 計算金額 ────────────────────────────────────
        subtotal     = sum(i['quantity'] * i['unit_price'] for i in sale_items)
        discount     = float(delivery_order.get('discount', 0))
        delivery_fee = float(delivery_order.get('delivery_fee', 0))
        # total_amount 只計食品金額（不含外送費，平台通常自留），避免虛高營收
        total        = round(subtotal - discount, 2)

        placed_str = delivery_order.get('placed_at', delivery_order.get('created_at', ''))
        try:
            placed_at = datetime.fromisoformat(
                placed_str.replace('Z','').replace('+00:00','')) \
                if placed_str else now
        except Exception:
            placed_at = now

        order_doc = {
            'order_no':          _gen_order_no(),
            'source':            platform,
            'order_type':        OrderType.DELIVERY,   # [P11]
            'delivery_order_id': del_oid,
            'external_order_no': delivery_order.get('external_order_no', ''),
            'customer_name':     delivery_order.get('customer_name', ''),
            'items': [{
                'menu_item_id':   i['menu_item_id'],
                'menu_item_name': i['menu_item_name'],
                'product_name':   i['product_name'],
                'unit':           i['unit'],
                'quantity':       i['quantity'],
                'unit_price':     i['unit_price'],
                'subtotal':       round(i['quantity'] * i['unit_price'], 2),
            } for i in sale_items],
            'subtotal':      round(subtotal, 2),
            'delivery_fee':  delivery_fee,
            'discount':      discount,
            'total_amount':  total,
            'payment_type':  delivery_order.get('payment_method', 'online'),
            'cash_amount':   0.0,
            'card_amount':   0.0,
            'change_amount': 0.0,
            'cashier':       operator,
            'remark':        delivery_order.get('note', ''),
            'status':        PosOrderStatus.COMPLETED,
            'created_at':    placed_at,
        }
        if store_id:
            order_doc['store_id'] = ObjectId(str(store_id))
        sid = str(cls._col().insert_one(order_doc).inserted_id)
        return {'success': True, 'sale_id': sid, 'skipped_items': skipped}

    @classmethod
    def create_from_cust_order(cls, cust_order: dict, operator: str) -> str:
        """
        顧客點單完成時，自動建立對應的銷售記錄（POS 版：不扣庫存）。
        回傳新建的 pos_order _id (str)，若已存在則回傳既有 _id。
        冪等：cust_order_id 有唯一索引，並發重複建立時回傳既有的那筆。
        """
        from pymongo.errors import DuplicateKeyError

        co_id = str(cust_order.get('_id', ''))
        existing = cls._col().find_one({'cust_order_id': co_id, 'source': 'cust_order'})
        if existing:
            return str(existing['_id'])

        now   = datetime.utcnow()
        total = float(cust_order.get('total', 0))
        sale_items = [{
            'menu_item_id': i.get('item_id') or None,
            'product_name': i.get('item_name', ''),
            'unit':         '份',
            'quantity':     int(i.get('qty', 1)),
            'unit_price':   float(i.get('price', 0)),
            'subtotal':     round(int(i.get('qty', 1)) * float(i.get('price', 0)), 2),
            'customizations_selected': i.get('customizations', []),
        } for i in cust_order.get('items', [])]

        order_doc = {
            'order_no':               f"CO-{cust_order.get('order_no', '')}",
            'items':                  sale_items,
            'subtotal':               total,
            'discount':               0.0,
            'total_amount':           total,
            'payment_type':           'cash',
            'cash_amount':            total,
            'card_amount':            0.0,
            'change_amount':          0.0,
            'provider_txn_id':        '',
            'cashier':                operator,
            'remark':                 f"顧客點單 桌號：{cust_order.get('table_no', '')}",
            'status':                 PosOrderStatus.COMPLETED,
            'source':                 'cust_order',
            'order_type':             OrderType.DINE_IN,   # [P11] 掃碼點餐在桌邊點
            'cust_order_id':          co_id,
            'created_at':             now,
        }
        if cust_order.get('store_id'):
            order_doc['store_id'] = ObjectId(str(cust_order['store_id']))
        try:
            return str(cls._col().insert_one(order_doc).inserted_id)
        except DuplicateKeyError:
            existing = cls._col().find_one({'cust_order_id': co_id, 'source': 'cust_order'})
            return str(existing['_id']) if existing else ''

    @classmethod
    def bulk_import(cls, rows: list) -> int:
        """
        批次匯入歷史銷售紀錄（僅寫入記錄，不執行庫存扣減）。
        支援從 export 匯出的 CSV 欄位，或自訂 JSON 陣列。
        回傳成功插入筆數。
        """
        docs = []
        for r in rows:
            order_no = str(r.get('order_no') or '').strip() or _gen_order_no()
            source   = str(r.get('source')   or 'pos').strip()

            def _f(key, default=0.0):
                try:    return float(r.get(key) or default)
                except: return default  # noqa: E722

            total_amount  = _f('total_amount')
            subtotal      = _f('subtotal', total_amount)
            discount      = _f('discount')
            cash_amount   = _f('cash_amount')
            card_amount   = _f('card_amount')
            change_amount = _f('change_amount')

            try:
                raw_ts = str(r.get('created_at') or '').rstrip('Z')
                created_at = datetime.fromisoformat(raw_ts) if raw_ts else datetime.utcnow()
            except (ValueError, TypeError):
                created_at = datetime.utcnow()

            status_raw = str(r.get('status') or PosOrderStatus.COMPLETED).strip()
            status = status_raw if status_raw in PosOrderStatus.IMPORTABLE else PosOrderStatus.COMPLETED

            docs.append({
                'order_no':      order_no,
                'source':        source,
                'cashier':       str(r.get('cashier')        or ''),
                'items':         [],          # 歷史匯入無品項明細
                'subtotal':      subtotal,
                'discount':      discount,
                'total_amount':  total_amount,
                'payment_type':  str(r.get('payment_type')   or 'cash'),
                'cash_amount':   cash_amount,
                'card_amount':   card_amount,
                'change_amount': change_amount,
                'remark':        str(r.get('remark')         or ''),
                **({'order_type': str(r.get('order_type')).strip()}
                   if str(r.get('order_type') or '').strip() in OrderType.ALL else {}),
                'status':        status,
                'created_at':    created_at,
                'imported':      True,        # 標記為匯入資料
            })

        if docs:
            cls._col().insert_many(docs)
        return len(docs)

    @classmethod
    def refund(cls, sid: str, reason: str, operator: str) -> dict:
        """
        退款：把 status 改為 refunded（POS 版無庫存可回補）。
        回傳 {'success': bool, 'error': str}
        """
        order = cls._col().find_one({'_id': ObjectId(sid), 'status': {'$in': list(PosOrderStatus.REFUNDABLE)}})
        if not order:
            return {'success': False, 'error': '銷售單不存在或已退款'}

        now = datetime.utcnow()
        cls._col().update_one(
            {'_id': ObjectId(sid)},
            {'$set': {'status': PosOrderStatus.REFUNDED, 'refund_reason': reason,
                      'refunded_by': operator, 'refunded_at': now}},
        )
        return {'success': True}

    @classmethod
    def void_delivery_sale(cls, delivery_order_id: str, platform: str,
                           operator: str, reason: str = '外送訂單取消') -> dict:
        """
        外送訂單取消時作廢對應銷售紀錄。
        以 compare-and-set（completed → refunded）確保並發／重複推播只執行一次。
        回傳 {'voided': bool, 'sale_id': str | None}
        """
        now = datetime.utcnow()
        order = cls._col().find_one_and_update(
            {'delivery_order_id': str(delivery_order_id), 'source': platform,
             'status': PosOrderStatus.COMPLETED},
            {'$set': {'status': PosOrderStatus.REFUNDED, 'refund_reason': reason,
                      'refunded_by': operator, 'refunded_at': now}},
        )
        if not order:
            return {'voided': False, 'sale_id': None}
        return {'voided': True, 'sale_id': str(order['_id'])}
