"""
收銀交班／開關帳（pos_shifts）

一家店同時只有一個「營業中」的班（共用一個錢櫃）：
  開班：輸入零用金 opening_cash
  交班：點鈔輸入 counted_cash，系統算出應有現金 expected_cash，差額 difference = counted − expected

應有現金 = 零用金 ＋ 班內現金收入 − 班內現金退款
  現金收入：班內建立、已成交（含之後被退款的）銷售的「收現－找零」（cash、mixed）
  現金退款：班內退款的現金銷售（退給顧客的金額，mixed 以收現淨額為上限）
"""
from datetime import datetime
from src.timeutil import utcnow

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from src.mongo import get_db
from src.models._serialize import to_json
from src.constants import PosOrderStatus

OPEN, CLOSED = 'open', 'closed'
CASH_TYPES = ['cash', 'mixed']
# 已成交過的銷售（付款失敗、處理中不算收入）
_SOLD = [PosOrderStatus.COMPLETED, PosOrderStatus.REFUNDING,
         PosOrderStatus.REFUNDED, PosOrderStatus.REFUND_ERROR]


def _fmt(doc):
    return to_json(doc, oid_keys=('store_id',))


class Shift:
    COLLECTION = 'pos_shifts'

    @classmethod
    def _col(cls):
        return get_db()[cls.COLLECTION]

    @classmethod
    def current(cls, store_id: str) -> dict | None:
        doc = cls._col().find_one({'store_id': ObjectId(store_id), 'status': OPEN})
        if not doc:
            return None
        d = _fmt(doc)
        d.update(cls.cash_summary(store_id, doc['opened_at'], utcnow(), doc.get('opening_cash', 0)))
        return d

    @classmethod
    def open(cls, store_id: str, operator: str, opening_cash: float, note: str = '') -> dict:
        """回傳 {'success', 'shift'|'error'}；已有營業中的班時失敗"""
        doc = {
            'store_id':     ObjectId(store_id),
            'status':       OPEN,
            'opened_by':    operator,
            'opened_at':    utcnow(),
            'opening_cash': round(float(opening_cash), 2),
            'open_note':    note,
        }
        if cls._col().find_one({'store_id': doc['store_id'], 'status': OPEN}, {'_id': 1}):
            return {'success': False, 'error': '這家店已有營業中的班，請先交班'}
        try:
            doc['_id'] = cls._col().insert_one(doc).inserted_id
        except DuplicateKeyError:   # 兩台同時開班：partial 唯一索引擋下
            return {'success': False, 'error': '這家店已有營業中的班，請先交班'}
        return {'success': True, 'shift': _fmt(doc)}

    @classmethod
    def close(cls, store_id: str, operator: str, counted_cash: float, note: str = '') -> dict:
        cur = cls._col().find_one({'store_id': ObjectId(store_id), 'status': OPEN})
        if not cur:
            return {'success': False, 'error': '目前沒有營業中的班'}
        now = utcnow()
        summ = cls.cash_summary(store_id, cur['opened_at'], now, cur.get('opening_cash', 0))
        counted = round(float(counted_cash), 2)
        upd = {
            'status':       CLOSED,
            'closed_by':    operator,
            'closed_at':    now,
            'counted_cash': counted,
            'difference':   round(counted - summ['expected_cash'], 2),
            'close_note':   note,
            **summ,
        }
        # compare-and-set：兩台同時交班只算一次
        doc = cls._col().find_one_and_update({'_id': cur['_id'], 'status': OPEN}, {'$set': upd},
                                             return_document=True)
        if not doc:
            return {'success': False, 'error': '這個班已經交班'}
        return {'success': True, 'shift': _fmt(doc)}

    @classmethod
    def cash_summary(cls, store_id: str, start: datetime, end: datetime, opening_cash: float) -> dict:
        col = get_db()['pos_orders']
        sid = ObjectId(store_id)
        sales = next(col.aggregate([
            {'$match': {'store_id': sid, 'created_at': {'$gte': start, '$lte': end},
                        'status': {'$in': _SOLD}}},
            {'$group': {'_id': None,
                        'count': {'$sum': 1},
                        'total': {'$sum': {'$ifNull': ['$total_amount', 0]}},
                        'cash':  {'$sum': {'$cond': [
                            {'$in': ['$payment_type', CASH_TYPES]},
                            {'$subtract': [{'$ifNull': ['$cash_amount', 0]},
                                           {'$ifNull': ['$change_amount', 0]}]}, 0]}}}},
        ]), {'count': 0, 'total': 0, 'cash': 0})
        refunds = 0.0
        for o in col.find({'store_id': sid, 'status': PosOrderStatus.REFUNDED,
                           'refunded_at': {'$gte': start, '$lte': end},
                           'payment_type': {'$in': CASH_TYPES}},
                          {'total_amount': 1, 'cash_amount': 1, 'change_amount': 1, 'payment_type': 1}):
            net_cash = float(o.get('cash_amount') or 0) - float(o.get('change_amount') or 0)
            amt = float(o.get('total_amount') or 0)
            refunds += min(amt, net_cash) if o.get('payment_type') == 'mixed' else amt
        cash_sales = round(float(sales['cash']), 2)
        return {
            'sales_count':   int(sales['count']),
            'sales_total':   round(float(sales['total']), 2),
            'cash_sales':    cash_sales,
            'cash_refunds':  round(refunds, 2),
            'expected_cash': round(float(opening_cash or 0) + cash_sales - refunds, 2),
        }

    @classmethod
    def find_all(cls, store_filter: dict = None, limit: int = 50, offset: int = 0) -> list:
        cur = cls._col().find(dict(store_filter or {})).sort('opened_at', -1).skip(offset).limit(limit)
        return [_fmt(d) for d in cur]
