"""
顧客訂單 Model
Collection: customer_orders
狀態: pending → processing → completed | cancelled
"""
from datetime import datetime, timedelta
from src.timeutil import utcnow
from bson import ObjectId
from src.mongo import get_db
from src.models._serialize import to_json, iso_utc
# [REFACTOR] 狀態集合與標籤遷移至 src/constants.py 統一管理，此處保留別名維持既有 import 相容
from src.constants import CustomerOrderStatus
from src.timeutil import local_today_str


ORDER_STATUS = CustomerOrderStatus.ALL
ORDER_STATUS_LABEL = CustomerOrderStatus.LABELS


def _fmt(doc) -> dict:
    d = to_json(doc, oid_keys=('store_id',))
    if d and isinstance(d.get('status_log'), list):
        d['status_log'] = [{**e, 'at': iso_utc(e.get('at'))} for e in d['status_log']]
    return d


class CustomerOrder:
    COLLECTION = 'customer_orders'

    @classmethod
    def _col(cls):
        return get_db()[cls.COLLECTION]

    # ── 建立訂單（顧客） ──────────────────────────
    @classmethod
    def create(cls, table_no: str, items: list, total: float,
               remark: str = '', menu_id: str = '',
               store_id=None) -> str:
        """
        建立訂單，回傳訂單 _id
        items: [{item_id, item_name, qty, price, customizations, note}]
        """
        now = utcnow()
        today_str = local_today_str()   # 營業日以台灣日期計（UTC 會讓 08:00 前的單算到前一天）
        counter = get_db()['counters'].find_one_and_update(
            {'_id': f'cust_order_{today_str}'},
            {'$inc': {'seq': 1}},
            upsert=True,
            return_document=True,
        )
        order_no = f"{today_str}-{counter['seq']:04d}"

        doc = {
            'order_no':   order_no,
            'order_date': today_str,
            'table_no':   table_no,
            'items':      items,
            'total':      total,
            'status':     CustomerOrderStatus.PENDING,
            'menu_id':    menu_id,
            'remark':     remark,
            'handled_by': '',
            'status_log': [],
            'created_at': now,
            'updated_at': now,
        }
        if store_id:
            doc['store_id'] = ObjectId(store_id)
        result = cls._col().insert_one(doc)
        return str(result.inserted_id)

    # ── 查詢 ──────────────────────────────────────
    @classmethod
    def find_all(cls, status: str = None, date: str = None,
                 limit: int = 100, store_filter: dict = None, offset: int = 0) -> list:
        """查詢訂單，預設最新100筆；offset 分頁（[U3]）"""
        q = dict(store_filter or {})
        if status and status in ORDER_STATUS:
            q['status'] = status
        if date:
            q['order_date'] = date
        docs = cls._col().find(q).sort([('created_at', -1), ('_id', -1)]).skip(max(0, offset)).limit(limit)
        return [_fmt(d) for d in docs]

    @classmethod
    def find_active(cls, store_filter: dict = None, limit: int = 500) -> list:
        """待處理 + 處理中 訂單（廚房顯示用）"""
        q = dict(store_filter or {})
        q['status'] = {'$in': list(CustomerOrderStatus.ACTIVE)}
        # [OPT] 加上 limit 上限，避免異常大量未結訂單拖垮查詢與 SSE 推播
        docs = cls._col().find(q).sort('created_at', 1).limit(limit)   # 先進先出
        return [_fmt(d) for d in docs]

    @classmethod
    def find_by_id(cls, oid: str, store_filter: dict = None) -> dict:
        try:
            q = {'_id': ObjectId(oid)}
            if store_filter:
                q.update(store_filter)
            doc = cls._col().find_one(q)
        except Exception:
            return None
        return _fmt(doc)

    # ── 更新狀態 ──────────────────────────────────
    @classmethod
    def update_status(cls, oid: str, status: str,
                      operator: str = '') -> bool:
        if status not in ORDER_STATUS:
            return False
        try:
            now = utcnow()
            result = cls._col().update_one(
                {'_id': ObjectId(oid)},
                {
                    '$set': {
                        'status':     status,
                        'handled_by': operator,
                        'updated_at': now,
                    },
                    '$push': {
                        'status_log': {'status': status, 'by': operator, 'at': now}
                    },
                }
            )
            return result.matched_count > 0
        except Exception:
            return False

    @classmethod
    def find_by_table(cls, table_no: str) -> list:
        """取得此桌今日所有訂單（顧客 SSE 用，先進先出）"""
        today = local_today_str()
        docs = cls._col().find(
            {'table_no': table_no, 'order_date': today}
        ).sort('created_at', 1)
        return [_fmt(d) for d in docs]

    @classmethod
    def table_version(cls, table_no: str) -> str:
        """本桌今日訂單的變更版本（筆數＋最後更新時間），顧客輪詢比對用"""
        q = {'table_no': table_no, 'order_date': local_today_str()}
        last = cls._col().find_one(q, {'updated_at': 1, 'created_at': 1}, sort=[('updated_at', -1)])
        stamp = ''
        if last:
            stamp = str(last.get('updated_at') or last.get('created_at') or '')
        return f"{cls._col().count_documents(q)}:{stamp}"

    # ── 統計 ──────────────────────────────────────
    @classmethod
    def today_stats(cls, store_filter: dict = None) -> dict:
        today = local_today_str()
        match = dict(store_filter or {})
        match['order_date'] = today
        pipeline = [
            {'$match': match},
            {'$group': {
                '_id':   '$status',
                'count': {'$sum': 1},
                'total': {'$sum': '$total'},
            }}
        ]
        result = {s: {'count': 0, 'total': 0.0} for s in ORDER_STATUS}
        for r in cls._col().aggregate(pipeline):
            s = r['_id']
            if s in result:
                result[s] = {'count': r['count'], 'total': round(r['total'], 2)}
        return result
