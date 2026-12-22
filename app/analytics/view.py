"""
營業概況 Blueprint  /analytics
[POS] 自 Python-ERP_WMS 分出：原本統計出入庫、毛利與庫存警示，改為銷售概況。

  GET /summary   儀表板：今日／本週／本月／本年的營業額、單數、客單價、退款、
                 各銷售管道占比、熱銷品項，以及待處理的掃碼點單與外送單數
期間以台灣時間（Asia/Taipei）切日，查詢時換成 UTC（資料庫一律存 UTC）。
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from flask import Blueprint, jsonify
from flask_jwt_extended import jwt_required

from src.mongo import get_db
from src.constants import PosOrderStatus, CustomerOrderStatus, DeliveryOrderStatus
from src.permissions import get_store_filter
from src.cache import cached_json

app_analytics = Blueprint('app_analytics', __name__)

TZ = ZoneInfo('Asia/Taipei')
TOP_ITEMS = 10
CACHE_TTL = 45   # 儀表板統計快取秒數


def _period_start(period: str, now_local: datetime = None) -> datetime:
    """回傳指定週期在台灣時間的起點，轉成不帶時區的 UTC（與資料庫 created_at 同格式）"""
    now = now_local or datetime.now(TZ)
    day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == 'day':
        start = day0
    elif period == 'week':
        start = day0 - timedelta(days=day0.weekday())
    elif period == 'month':
        start = day0.replace(day=1)
    elif period == 'year':
        start = day0.replace(month=1, day=1)
    else:
        raise ValueError(f'unknown period: {period}')
    return start.astimezone(timezone.utc).replace(tzinfo=None)


def _sales_stats(start: datetime, scope: dict) -> dict:
    """期間內銷售：營業額、單數、客單價、退款，以及各來源（POS／掃碼／外送平台）"""
    col = get_db()['pos_orders']
    match = {'created_at': {'$gte': start}, **scope}
    rows = list(col.aggregate([
        {'$match': match},
        {'$group': {
            '_id': {'status': '$status', 'source': {'$ifNull': ['$source', 'pos']}},
            'orders': {'$sum': 1},
            'amount': {'$sum': {'$ifNull': ['$total_amount', 0]}},
        }},
    ]))
    revenue = orders = refund_orders = 0
    refund_amount = 0.0
    by_source = {}
    for r in rows:
        status, source = r['_id']['status'], r['_id']['source']
        if status == PosOrderStatus.COMPLETED:
            revenue += r['amount']
            orders += r['orders']
            s = by_source.setdefault(source, {'orders': 0, 'amount': 0.0})
            s['orders'] += r['orders']
            s['amount'] = round(s['amount'] + r['amount'], 2)
        elif status == PosOrderStatus.REFUNDED:
            refund_orders += r['orders']
            refund_amount += r['amount']
    return {
        'revenue':       round(revenue, 2),
        'orders':        orders,
        'avg_ticket':    round(revenue / orders, 2) if orders else 0,
        'refund_orders': refund_orders,
        'refund_amount': round(refund_amount, 2),
        'by_source':     by_source,
    }


def _top_items(start: datetime, scope: dict) -> list:
    """期間內熱銷品項（已完成的銷售，依數量排序；與 /pos/summary 共用 PosOrder.top_items_pipeline）"""
    from src.models.pos import PosOrder
    col = get_db()['pos_orders']
    return [
        {'name': r['_id'] or '（未命名）', 'qty': r['quantity'], 'amount': round(r['amount'], 2)}
        for r in col.aggregate([
            {'$match': {'created_at': {'$gte': start}, 'status': PosOrderStatus.COMPLETED, **scope}},
            *PosOrder.top_items_pipeline(TOP_ITEMS),
        ])
    ]


def _scope_key(scope: dict) -> str:
    """快取 key 用：總部 'hq'，店家帳號為可見店家 ID 排序後串接"""
    if not scope:
        return 'hq'
    ids = (scope.get('store_id') or {}).get('$in') if isinstance(scope.get('store_id'), dict) else [scope.get('store_id')]
    return ','.join(sorted(str(i) for i in (ids or []))) or 'none'


def _period_stats(scope: dict) -> dict:
    result = {}
    for period in ('day', 'week', 'month', 'year'):
        start = _period_start(period)
        stats = _sales_stats(start, scope)
        stats['top_items'] = _top_items(start, scope)
        result[period] = stats
    return result


@app_analytics.route('/summary', methods=['GET'])
@jwt_required()
def summary():
    """
    儀表板營業概況
    ---
    tags:
      - 分析
    security:
      - Bearer: []
    responses:
      200:
        description: "data = {day|week|month|year: {revenue, orders, avg_ticket, refund_orders, refund_amount, by_source, top_items}, pending: {cust_orders, delivery_orders}}"
    """
    scope = get_store_filter()                      # [A2] 店家帳號只統計本店
    # 日／週／月／年要跑 8 次 aggregation（整年的部分每次掃一年份），依店家範圍快取 CACHE_TTL 秒；
    # 待處理件數要即時，不快取
    today = datetime.now(TZ).strftime('%Y%m%d')
    result = dict(cached_json(f'cache:analytics:{today}:{_scope_key(scope)}', CACHE_TTL,
                              lambda: _period_stats(scope)))

    db = get_db()
    result['pending'] = {
        'cust_orders': db['customer_orders'].count_documents({
            'status': {'$in': [CustomerOrderStatus.PENDING, CustomerOrderStatus.PROCESSING]},
            **scope}),
        'delivery_orders': db['delivery_orders'].count_documents({
            'status': {'$in': [DeliveryOrderStatus.NEW]},
            **get_store_filter('store_ref')}),
    }
    return jsonify({'success': True, 'data': result})
