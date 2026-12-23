"""
POS 收銀 Blueprint  /pos
  POST /sale                      結帳
  GET  /sales                     查詢銷售記錄
  GET  /sales/export              匯出 CSV
  POST /sales/import              匯入 CSV / JSON（admin）
  GET  /sales/<sid>               查詢單筆
  POST /sales/<sid>/refund        退款
  GET  /payment-methods           取得付款方式
  PUT  /payment-methods           更新付款方式（admin）
  GET  /linepay-settings          取得 LINE Pay 設定
  PUT  /linepay-settings          更新 LINE Pay 設定（admin）
  GET  /zpay-settings             取得全支付設定
  PUT  /zpay-settings             更新全支付設定（admin）
  GET  /summary                   銷售報表（支援 day / week / month / year）
"""
import csv
import io
import json
import logging
# [OPT] 報表 groupby 改由 MongoDB aggregation 處理，defaultdict 已不需要
from datetime import datetime, timedelta
from src.timeutil import utcnow

from bson import ObjectId
from flask import Blueprint, request, jsonify, Response, stream_with_context
from src.permissions import store_scoped  # 店家隔離標記
from flask_jwt_extended import jwt_required, get_jwt_identity

from src.models.pos import PosOrder
from src.models.log import Log
from src.schemas.base import validate_payload  # [REFACTOR] pydantic 驗證層
from src.schemas.domain import PosCheckout
from src.permissions import require_role, require_hq, get_store_filter
# [REFACTOR] 狀態字串改由 src/constants.py 統一管理
from src.constants import PosOrderStatus
from src.timeutil import local_today_str, local_to_utc, local_date_range_to_utc
# [REFACTOR] 結帳/退款業務邏輯（含 LINE Pay / 全支付 provider 工廠 _get_linepay/_get_zpay）
#            移至 src/services/pos_service.py，view 僅負責 request 解析與 jsonify
from src.services.pos_service import PosService
from app.extensions import limiter

logger  = logging.getLogger(__name__)
app_pos = Blueprint('app_pos', __name__)


@app_pos.route('/manifest.json')
def manifest():
    """PWA manifest — 鎖定橫向方向"""
    return jsonify({
        'name': 'POS 收銀',
        'short_name': 'POS',
        'start_url': '/pos',
        'display': 'standalone',
        'orientation': 'landscape',
        'background_color': '#1e2235',
        'theme_color': '#1e2235',
        'scope': '/',
        'icons': [{'src': '/pos-icon.svg', 'sizes': 'any', 'type': 'image/svg+xml', 'purpose': 'any'}],
    })


# ─────────────────────────────────────────────────────────────
#  [P14] 未登入的 POS：唯讀公開菜單
# ─────────────────────────────────────────────────────────────
_PUBLIC_ITEM_KEYS   = ('_id', 'name', 'description', 'price', 'category', 'sort_order', 'status', 'color')
_PUBLIC_GROUP_KEYS  = ('_id', 'name', 'type', 'required', 'color', 'sort_order')
_PUBLIC_CHOICE_KEYS = ('_id', 'name', 'extra_price', 'is_default')


def _public_menu(m: dict) -> dict:
    """只留 POS 顯示需要的欄位；只含上架品項（status=1）"""
    items = []
    for it in m.get('items') or []:
        if int(it.get('status', 1)) != 1:
            continue
        pub = {k: it[k] for k in _PUBLIC_ITEM_KEYS if k in it}
        pub['applied_groups'] = [
            {**{k: g[k] for k in _PUBLIC_GROUP_KEYS if k in g},
             'choices': [{k: c[k] for k in _PUBLIC_CHOICE_KEYS if k in c} for c in g.get('choices') or []]}
            for g in it.get('applied_groups') or []
        ]
        items.append(pub)
    return {
        '_id':        m['_id'],
        'name':       m.get('name', ''),
        'store_id':   m.get('store_id'),
        'categories': [{k: c.get(k) for k in ('_id', 'name', 'sort_order', 'status')}
                       for c in m.get('categories') or []],
        'items':      items,
    }


@app_pos.route('/public/menu', methods=['GET'])
@limiter.limit("60 per minute")
def public_menu():
    """
    未登入的 POS 顯示用：指定店家的上架菜單（唯讀，不需登入）
    ---
    tags:
      - POS
    parameters:
      - {in: query, name: store, type: string, required: true, description: "店家 ID（裝置上次登入的店家）"}
    responses:
      200: {description: "{store: {_id, name}, menus: [...], default_menu_id}"}
      404: {description: 店家不存在}
    """
    from src.models.store import Store
    from src.models.menu import Menu
    from src.models.settings import SystemSettings
    from src.cache import cached_json
    sid = request.args.get('store', '').strip()
    try:
        sid_oid = ObjectId(sid)
    except Exception:   # ID 格式錯誤才回 404；資料庫錯誤照常往外拋（不再被吞成「店家不存在」）
        return jsonify({'success': False, 'message': '店家不存在'}), 404

    def _produce():
        store = Store.find_by_id(sid)
        if not store:
            return None   # 不快取「不存在」
        # 查詢條件直接帶本店＋共用菜單（原本撈全部店家的菜單再在 Python 過濾）
        menus = Menu.find_all(status=1, store_filter={'store_id': {'$in': [sid_oid, None]}})
        default_menu_id = SystemSettings.get('pos_default_menu_id') or ''
        if not any(m['_id'] == default_menu_id for m in menus):
            default_menu_id = ''
        return {
            'store':           {'_id': store['_id'], 'name': store.get('name', '')},
            'menus':           [_public_menu(m) for m in menus],
            'default_menu_id': default_menu_id,
        }

    # 未登入的 POS 每次開頁都打：依店家快取，菜單異動時與掃碼點餐菜單快取一起清除（app/menu/view.py）
    data = cached_json(f'cache:pos_public_menu:{sid}', PUBLIC_MENU_CACHE_TTL, _produce)
    if data is None:
        return jsonify({'success': False, 'message': '店家不存在'}), 404
    resp = jsonify({'success': True, 'data': data})
    resp.headers['Cache-Control'] = 'no-store'
    return resp


@app_pos.route('/bootstrap', methods=['GET'])
@jwt_required()
@require_role('admin', 'operator', 'cashier')
def pos_bootstrap():
    """
    POS 開機一次取得收銀需要的資料（收銀員可讀，不含任何金鑰）：
    作業店家可用的上架菜單、付款方式、折扣預設、預設菜單、該店發票旗標。
    取代原本 POS 分別呼叫 /menu/、/pos/payment-methods、/settings/、/invoice/pos-flags。
    ---
    tags:
      - POS
    security:
      - Bearer: []
    parameters:
      - {in: query, name: store_id, type: string, description: "作業店家（留空＝帳號可見的全部菜單、全域發票設定）"}
    responses:
      200: {description: "{menus, payment_methods, discount_presets, default_menu_id, invoice: {enabled, auto_issue}}"}
      404: {description: 無權存取該店家}
    """
    from src.models.menu import Menu
    from src.models.settings import SystemSettings
    from src.permissions import store_allowed
    from app.invoice.view import pos_invoice_flags
    sid = request.args.get('store_id', '').strip() or None
    if sid and not store_allowed(sid):
        return jsonify({'success': False, 'message': '店家不存在'}), 404
    menus = Menu.find_all(status=1, store_filter=get_store_filter())
    if sid:
        menus = [m for m in menus if not m.get('store_id') or m.get('store_id') == sid]
    default_menu_id = SystemSettings.get('pos_default_menu_id') or ''
    if not any(m['_id'] == default_menu_id for m in menus):
        default_menu_id = ''
    resp = jsonify({'success': True, 'data': {
        'menus':            menus,
        'payment_methods':  SystemSettings.get('pos_payment_methods', _DEFAULT_PAY_METHODS),
        'discount_presets': SystemSettings.get('pos_discount_presets') or [],
        'default_menu_id':  default_menu_id,
        'invoice':          pos_invoice_flags(sid),
        # 閒置自動登出（分鐘，0＝關閉）：共用平板上避免下一位員工用前一位的帳號結帳、退款
        'idle_lock_minutes': int(SystemSettings.get('pos_idle_lock_minutes', DEFAULT_IDLE_LOCK_MINUTES) or 0),
    }})
    resp.headers['Cache-Control'] = 'no-store'
    return resp


# ─────────────────────────────────────────────────────────────
#  收銀交班／開關帳
# ─────────────────────────────────────────────────────────────

def _shift_store_id(source: dict):
    """作業店家：帶 store_id 時驗證權限；沒帶時用帳號所屬店家。回傳 (store_id, error_response)"""
    from src.permissions import store_allowed, get_current_store_id
    sid = str(source.get('store_id') or '').strip() or get_current_store_id()
    if not sid:
        return None, (jsonify({'success': False, 'message': '請指定店家'}), 400)
    if not store_allowed(sid):
        return None, (jsonify({'success': False, 'message': '店家不存在'}), 404)
    try:
        ObjectId(sid)
    except Exception:
        return None, (jsonify({'success': False, 'message': '店家不存在'}), 404)
    return sid, None


def _money(v, field):
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(f'{field}格式錯誤')
    if x < 0 or x > 10_000_000:
        raise ValueError(f'{field}需介於 0 到 10,000,000')
    return x


@app_pos.route('/shift/current', methods=['GET'])
@jwt_required()
@require_role('admin', 'operator', 'cashier')
@store_scoped
def shift_current():
    """
    目前營業中的班（含即時的現金收入、退款與應有現金）；沒有則 data 為 null
    ---
    tags:
      - POS
    security:
      - Bearer: []
    parameters:
      - {in: query, name: store_id, type: string}
    """
    from src.models.shift import Shift
    sid, err = _shift_store_id(request.args)
    if err:
        return err
    return jsonify({'success': True, 'data': Shift.current(sid)})


@app_pos.route('/shift/open', methods=['POST'])
@jwt_required()
@require_role('admin', 'operator', 'cashier')
@store_scoped
def shift_open():
    """
    開班：輸入零用金
    ---
    tags:
      - POS
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        schema:
          properties:
            store_id:     {type: string}
            opening_cash: {type: number}
            note:         {type: string}
    responses:
      201: {description: 開班成功}
      409: {description: 已有營業中的班}
    """
    from src.models.shift import Shift
    data = request.get_json(silent=True) or {}
    sid, err = _shift_store_id(data)
    if err:
        return err
    try:
        opening = _money(data.get('opening_cash', 0), '零用金')
    except ValueError as e:
        return jsonify({'success': False, 'message': str(e)}), 400
    operator = get_jwt_identity()
    r = Shift.open(sid, operator, opening, str(data.get('note') or '')[:200])
    if not r['success']:
        return jsonify({'success': False, 'message': r['error']}), 409
    Log.create(operator, 'POS 開班', f"store_id={sid} opening_cash={opening:g}")
    return jsonify({'success': True, 'data': r['shift']}), 201


@app_pos.route('/shift/close', methods=['POST'])
@jwt_required()
@require_role('admin', 'operator', 'cashier')
@store_scoped
def shift_close():
    """
    交班：輸入點鈔金額，回傳應有現金與差額
    ---
    tags:
      - POS
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        schema:
          properties:
            store_id:     {type: string}
            counted_cash: {type: number}
            note:         {type: string}
    responses:
      200: {description: "交班成功：{expected_cash, counted_cash, difference, cash_sales, cash_refunds, ...}"}
      409: {description: 沒有營業中的班}
    """
    from src.models.shift import Shift
    data = request.get_json(silent=True) or {}
    sid, err = _shift_store_id(data)
    if err:
        return err
    if data.get('counted_cash') in (None, ''):
        return jsonify({'success': False, 'message': '請輸入點鈔金額'}), 400
    try:
        counted = _money(data.get('counted_cash'), '點鈔金額')
    except ValueError as e:
        return jsonify({'success': False, 'message': str(e)}), 400
    operator = get_jwt_identity()
    r = Shift.close(sid, operator, counted, str(data.get('note') or '')[:200])
    if not r['success']:
        return jsonify({'success': False, 'message': r['error']}), 409
    s = r['shift']
    Log.create(operator, 'POS 交班',
               f"store_id={sid} expected={s['expected_cash']:g} counted={counted:g} diff={s['difference']:g}")
    return jsonify({'success': True, 'data': s})


@app_pos.route('/shifts', methods=['GET'])
@jwt_required()
@require_role('admin', 'operator')
def shift_list():
    """
    交班紀錄（依店家隔離，新到舊）
    ---
    tags:
      - POS
    security:
      - Bearer: []
    parameters:
      - {in: query, name: limit, type: integer}
      - {in: query, name: offset, type: integer}
    """
    from src.models.shift import Shift
    limit = max(1, min(request.args.get('limit', 50, type=int) or 50, 200))
    offset = max(0, request.args.get('offset', 0, type=int) or 0)
    return jsonify({'success': True, 'data': Shift.find_all(get_store_filter(), limit, offset)})


# ─────────────────────────────────────────────────────────────
#  銷售
# ─────────────────────────────────────────────────────────────

@app_pos.route('/sale', methods=['POST'])
@jwt_required()
@require_role('admin', 'operator', 'cashier')
@store_scoped
def create_sale():
    """
    建立 POS 銷售（結帳）
    ---
    tags:
      - POS
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        required: true
        schema:
          required: [items, payment]
          properties:
            store_id:      {type: string, description: "總部帳號指定銷售歸屬店家；店家帳號自動帶入"}
            items:         {type: array, description: "[{menu_item_id, product_name, quantity, unit_price, customizations_selected}]"}
            payment:       {type: object}
            discount:      {type: number}
            remark:        {type: string}
    responses:
      201: {description: 結帳成功}
      400: {description: 資料有誤或第三方支付失敗}
    """
    # [REFACTOR] 輸入驗證 / LINE Pay·全支付扣款 / store_id 解析 / 訂單建立 / Log
    #            等業務邏輯在 PosService.checkout（src/services/pos_service.py）
    data = request.get_json(silent=True) or {}
    # [REFACTOR] pydantic 頂層結構驗證（必填/業務檢查仍在 service 內，訊息不變）
    _, _err = validate_payload(PosCheckout, data)
    if _err:
        return _err
    body, status = PosService.checkout(data=data, operator=get_jwt_identity())
    return jsonify(body), status


@app_pos.route('/sales', methods=['GET'])
@jwt_required()
@require_role('admin', 'operator', 'cashier')
def list_sales():
    """
    查詢銷售記錄
    ---
    tags:
      - POS
    security:
      - Bearer: []
    parameters:
      - {in: query, name: date_from,  type: string, description: "YYYY-MM-DD"}
      - {in: query, name: date_to,    type: string, description: "YYYY-MM-DD"}
      - {in: query, name: cashier,    type: string}
      - {in: query, name: status,     type: string, enum: [completed, refunded]}
      - {in: query, name: source,     type: string, description: "pos/ubereats/foodpanda"}
      - {in: query, name: limit,      type: integer}
    responses:
      200: {description: 成功}
    """
    date_from_str = request.args.get('date_from', '')
    date_to_str   = request.args.get('date_to',   '')
    cashier       = request.args.get('cashier',    '')
    status        = request.args.get('status',     '')
    source        = request.args.get('source',     '')
    try:
        limit = max(1, min(int(request.args.get('limit', 50)), 500))   # limit=0 在 pymongo 代表不限筆數，需擋下
    except ValueError:
        return jsonify({'success': False, 'message': 'limit 必須為整數'}), 400

    try:
        # 篩選日期為台灣日期，換成 UTC 區間查詢（DB 存 UTC）
        date_from, date_to = local_date_range_to_utc(date_from_str, date_to_str)
    except ValueError:
        return jsonify({'success': False, 'message': '日期格式錯誤，請使用 YYYY-MM-DD'}), 400

    data = PosOrder.find_all(
        date_from=date_from, date_to=date_to,
        cashier=cashier or None, status=status or None,
        source=source or None, limit=limit,
        store_filter=get_store_filter(),
        offset=max(0, request.args.get('offset', 0, type=int) or 0),   # [U3]
    )
    return jsonify({'success': True, 'data': data})


# ─── 匯出 CSV ─────────────────────────────────────────────────

@app_pos.route('/sales/export', methods=['GET'])
@jwt_required()
@require_role('admin', 'operator', 'cashier')
def export_sales():
    """
    匯出銷售記錄為 CSV（不限筆數，依目前篩選條件）
    ---
    tags:
      - POS
    security:
      - Bearer: []
    parameters:
      - {in: query, name: date_from,  type: string}
      - {in: query, name: date_to,    type: string}
      - {in: query, name: cashier,    type: string}
      - {in: query, name: status,     type: string}
      - {in: query, name: source,     type: string}
    responses:
      200: {description: CSV 檔案下載}
    """
    date_from_str = request.args.get('date_from', '')
    date_to_str   = request.args.get('date_to',   '')
    cashier       = request.args.get('cashier',    '')
    status        = request.args.get('status',     '')
    source        = request.args.get('source',     '')

    try:
        # 篩選日期為台灣日期，換成 UTC 區間查詢（DB 存 UTC）
        date_from, date_to = local_date_range_to_utc(date_from_str, date_to_str)
    except ValueError:
        return jsonify({'success': False, 'message': '日期格式錯誤，請使用 YYYY-MM-DD'}), 400

    # [OPT-MEM] 逐筆讀取 cursor 的真串流（見 PosOrder.iter_export），不先整批載入記憶體
    rows = PosOrder.iter_export(
        date_from=date_from, date_to=date_to,
        cashier=cashier or None, status=status or None,
        source=source or None,
        store_filter=get_store_filter(),
    )

    HEADERS = [
        'order_no', 'source', 'cashier',
        'items_count', 'subtotal', 'discount', 'total_amount',
        'payment_type', 'cash_amount', 'change_amount',
        'status', 'remark', 'created_at', 'order_type',
    ]

    def generate():
        buf = io.StringIO()
        w   = csv.writer(buf)
        w.writerow(HEADERS)
        yield buf.getvalue(); buf.seek(0); buf.truncate()
        for r in rows:
            items_count = sum(i.get('quantity', 0) for i in (r.get('items') or []))
            w.writerow([
                r.get('order_no', ''),
                r.get('source', 'pos'),
                r.get('cashier', ''),
                items_count,
                r.get('subtotal', 0),
                r.get('discount', 0),
                r.get('total_amount', 0),
                r.get('payment_type', ''),
                r.get('cash_amount', 0),
                r.get('change_amount', 0),
                r.get('status', ''),
                r.get('remark', ''),
                r.get('created_at', ''),
                r.get('order_type', ''),
            ])
            yield buf.getvalue(); buf.seek(0); buf.truncate()

    ts       = utcnow().strftime('%Y%m%d_%H%M%S')
    filename = f'pos_sales_{ts}.csv'
    return Response(
        stream_with_context(generate()),
        mimetype='text/csv; charset=utf-8-sig',
        headers={
            'Content-Disposition': f'attachment; filename="{filename}"',
            'X-Accel-Buffering': 'no',
        },
    )


# ─── 匯入 CSV / JSON ──────────────────────────────────────────

@app_pos.route('/sales/import', methods=['POST'])
@jwt_required()
@require_role('admin')
@require_hq   # [SEC] 匯入的歷史銷售沒有店家，只有總部看得到，店家帳號匯入會污染總部報表
def import_sales():
    """
    批次匯入歷史銷售記錄（僅限 admin）
    ---
    tags:
      - POS
    security:
      - Bearer: []
    consumes:
      - multipart/form-data
    parameters:
      - {in: formData, name: file, type: file, description: "CSV 或 JSON 檔案"}
    responses:
      200: {description: 匯入成功，回傳 inserted 筆數}
      400: {description: 格式錯誤}
    """
    rows: list = []

    if request.files.get('file'):
        f   = request.files['file']
        raw = f.read().decode('utf-8-sig', errors='replace')
        if f.filename.lower().endswith('.json'):
            try:
                rows = json.loads(raw)
                if not isinstance(rows, list):
                    return jsonify({'success': False, 'message': 'JSON 必須為陣列'}), 400
            except Exception as e:
                logger.warning('POS 銷售匯入 JSON 解析失敗: %s', e)  # [OPT] 補記錄，不再無聲吞例外
                return jsonify({'success': False, 'message': 'JSON 格式錯誤'}), 400
        else:
            reader = csv.DictReader(io.StringIO(raw))
            rows   = list(reader)
    else:
        body = request.get_json(silent=True)
        if isinstance(body, list):
            rows = body
        elif isinstance(body, dict) and 'data' in body:
            rows = body['data']

    if not rows:
        return jsonify({'success': False, 'message': '無可匯入的資料'}), 400

    inserted = PosOrder.bulk_import(rows)
    operator = get_jwt_identity()
    Log.create(operator, 'POS 銷售匯入', f'inserted={inserted}')
    return jsonify({'success': True, 'inserted': inserted})


# ─── 查詢單筆 / 退款 ──────────────────────────────────────────

@app_pos.route('/sales/<sid>', methods=['GET'])
@jwt_required()
@require_role('admin', 'operator', 'cashier')
@store_scoped
def get_sale(sid):
    """
    查詢單筆銷售
    ---
    tags:
      - POS
    security:
      - Bearer: []
    parameters:
      - {in: path, name: sid, type: string, required: true}
    responses:
      200: {description: 成功}
      404: {description: 不存在}
    """
    order = PosOrder.find_by_id(sid, store_filter=get_store_filter())
    if not order:
        return jsonify({'success': False, 'message': '銷售單不存在'}), 404
    return jsonify({'success': True, 'data': order})


@app_pos.route('/sales/<sid>/refund', methods=['POST'])
@jwt_required()
@require_role('admin', 'operator')
@store_scoped
def refund_sale(sid):
    """
    退款（限 admin / operator）
    ---
    tags:
      - POS
    security:
      - Bearer: []
    parameters:
      - {in: path, name: sid, type: string, required: true}
      - in: body
        name: body
        schema:
          properties:
            reason: {type: string}
    responses:
      200: {description: 退款成功}
      400: {description: 失敗}
    """
    data   = request.get_json(silent=True) or {}
    reason = data.get('reason', '').strip()

    # [REFACTOR] 原子搶佔退款名額（completed → refunding，防並發雙重退款）/
    #            LINE Pay·全支付第三方退款（失敗回復 completed）/ Log
    #            等業務邏輯移至 PosService.refund（src/services/pos_service.py），
    #            回傳 payload 與狀態碼與原實作完全一致
    body, status = PosService.refund(sid, reason, operator=get_jwt_identity(),
                                     store_filter=get_store_filter())   # [SEC] 只能退本店的單
    return jsonify(body), status


# ─────────────────────────────────────────────────────────────
#  POS 付款方式設定
# ─────────────────────────────────────────────────────────────

DEFAULT_IDLE_LOCK_MINUTES = 10
PUBLIC_MENU_CACHE_TTL = 45   # 未登入 POS 菜單快取秒數

_DEFAULT_PAY_METHODS = [
    {'id': 'cash', 'label': '現金', 'enabled': True, 'has_cash': True, 'sort_order': 0},
]


def _sync_payment_method(pay_id: str, default_label: str, enabled: bool) -> None:
    """
    將第三方支付付款方式與 pos_payment_methods 清單同步。

    規則：
      - enabled=True：清單中已存在同 id → 只更新 enabled=True；
                      不存在 → 新增一筆。
      - enabled=False：清單中已存在同 id → 只更新 enabled=False；
                       不存在 → 不新增（停用不需要加入清單）。
    """
    from src.models.settings import SystemSettings
    methods = SystemSettings.get('pos_payment_methods', _DEFAULT_PAY_METHODS)
    match   = next((m for m in methods if m.get('id') == pay_id), None)

    if match:
        if match.get('enabled') != enabled:
            match['enabled'] = enabled
            SystemSettings.set('pos_payment_methods', methods)
    elif enabled:
        methods.append({
            'id':         pay_id,
            'label':      default_label,
            'enabled':    True,
            'has_cash':   False,
            'sort_order': len(methods),
        })
        SystemSettings.set('pos_payment_methods', methods)


@app_pos.route('/payment-methods', methods=['GET'])
@jwt_required()
def get_payment_methods():
    """取得 POS 付款方式清單"""
    from src.models.settings import SystemSettings
    methods = SystemSettings.get('pos_payment_methods', _DEFAULT_PAY_METHODS)
    return jsonify({'success': True, 'data': methods})


@app_pos.route('/payment-methods', methods=['PUT'])
@jwt_required()
@require_role('admin')
@require_hq   # [SEC] 全系統共用設定，限總部（CLAUDE.md 多店家硬規則）
def update_payment_methods():
    """更新 POS 付款方式（僅限 admin）"""
    from src.models.settings import SystemSettings
    data      = request.get_json(silent=True) or {}
    raw       = data.get('methods', [])
    validated = []
    for i, m in enumerate(raw):
        mid   = str(m.get('id', '')).strip()
        label = str(m.get('label', '')).strip()
        if not mid or not label:
            continue
        validated.append({
            'id':         mid,
            'label':      label,
            'enabled':    bool(m.get('enabled', True)),
            'has_cash':   bool(m.get('has_cash', False)),
            'sort_order': int(m.get('sort_order', i)),
        })
    if not validated:
        return jsonify({'success': False, 'message': '至少需要一種付款方式'}), 400
    SystemSettings.set('pos_payment_methods', validated)
    Log.create(get_jwt_identity(), '更新 POS 付款方式',
               ', '.join(f"{m['label']}({'啟用' if m['enabled'] else '停用'})" for m in validated))
    return jsonify({'success': True})


# ─────────────────────────────────────────────────────────────
#  LINE Pay 設定
# ─────────────────────────────────────────────────────────────

@app_pos.route('/linepay-settings', methods=['GET'])
@jwt_required()
@require_role('admin', 'operator')
def get_linepay_settings():
    """
    取得 LINE Pay 設定（channel_secret 回傳遮蔽值）
    ---
    tags:
      - POS
    security:
      - Bearer: []
    responses:
      200: {description: 成功}
    """
    from src.models.settings import SystemSettings
    s = SystemSettings.get('linepay_settings') or {}
    return jsonify({'success': True, 'data': {
        'enabled':        s.get('enabled',        False),
        'channel_id':     s.get('channel_id',     ''),
        'channel_secret': '******' if s.get('channel_secret') else '',
        'sandbox':        s.get('sandbox',        True),
    }})


@app_pos.route('/linepay-settings', methods=['PUT'])
@jwt_required()
@require_role('admin')
@require_hq   # [SEC] 全系統共用設定，限總部（CLAUDE.md 多店家硬規則）
def update_linepay_settings():
    """
    更新 LINE Pay 設定（僅限 admin）
    ---
    tags:
      - POS
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        required: true
        schema:
          properties:
            enabled:        {type: boolean}
            channel_id:     {type: string}
            channel_secret: {type: string}
            sandbox:        {type: boolean}
    responses:
      200: {description: 成功}
    """
    from src.models.settings import SystemSettings
    body     = request.get_json(silent=True) or {}
    existing = SystemSettings.get('linepay_settings') or {}

    secret_input = str(body.get('channel_secret', '')).strip()
    channel_secret = existing.get('channel_secret', '') \
        if secret_input in ('', '******') else secret_input

    updated = {
        'enabled':        bool(body.get('enabled',    existing.get('enabled', False))),
        'channel_id':     str(body.get('channel_id',  existing.get('channel_id', ''))).strip(),
        'channel_secret': channel_secret,
        'sandbox':        bool(body.get('sandbox',    existing.get('sandbox', True))),
    }
    SystemSettings.set('linepay_settings', updated)

    _sync_payment_method('linepay', 'LINE Pay', updated['enabled'])

    Log.create(get_jwt_identity(), '更新 LINE Pay 設定',
               f"enabled={updated['enabled']} sandbox={updated['sandbox']}")
    return jsonify({'success': True})


# ─────────────────────────────────────────────────────────────
#  全支付設定
# ─────────────────────────────────────────────────────────────

@app_pos.route('/zpay-settings', methods=['GET'])
@jwt_required()
@require_role('admin')
def get_zpay_settings():
    """取得全支付設定（merchant_secret 遮蔽）"""
    from src.models.settings import SystemSettings
    s = SystemSettings.get('zpay_settings') or {}
    return jsonify({'success': True, 'data': {
        'enabled':         s.get('enabled',         False),
        'merchant_id':     s.get('merchant_id',     ''),
        'merchant_secret': '******' if s.get('merchant_secret') else '',
        'sandbox':         s.get('sandbox',         True),
    }})


@app_pos.route('/zpay-settings', methods=['PUT'])
@jwt_required()
@require_role('admin')
@require_hq   # [SEC] 全系統共用設定，限總部（CLAUDE.md 多店家硬規則）
def update_zpay_settings():
    """更新全支付設定（僅限 admin）"""
    from src.models.settings import SystemSettings
    body     = request.get_json(silent=True) or {}
    existing = SystemSettings.get('zpay_settings') or {}

    secret_input    = str(body.get('merchant_secret', '')).strip()
    merchant_secret = existing.get('merchant_secret', '') \
        if secret_input in ('', '******') else secret_input

    updated = {
        'enabled':         bool(body.get('enabled',      existing.get('enabled', False))),
        'merchant_id':     str(body.get('merchant_id',   existing.get('merchant_id', ''))).strip(),
        'merchant_secret': merchant_secret,
        'sandbox':         bool(body.get('sandbox',      existing.get('sandbox', True))),
    }
    SystemSettings.set('zpay_settings', updated)

    _sync_payment_method('zpay', '全支付', updated['enabled'])

    Log.create(get_jwt_identity(), '更新全支付設定',
               f"enabled={updated['enabled']} sandbox={updated['sandbox']}")
    return jsonify({'success': True})


# ─────────────────────────────────────────────────────────────
#  銷售報表（日 / 週 / 月 / 年）
# ─────────────────────────────────────────────────────────────

def _period_range(period: str, ref: datetime):
    """依 period 與參考日期計算 (start, end) 的 datetime tuple。"""
    if period == 'week':
        # ISO 週：週一為開始
        monday = ref - timedelta(days=ref.weekday())
        start  = datetime(monday.year, monday.month, monday.day)
        end    = start + timedelta(days=7) - timedelta(seconds=1)
    elif period == 'month':
        start = datetime(ref.year, ref.month, 1)
        if ref.month == 12:
            end = datetime(ref.year + 1, 1, 1) - timedelta(seconds=1)
        else:
            end = datetime(ref.year, ref.month + 1, 1) - timedelta(seconds=1)
    elif period == 'year':
        start = datetime(ref.year, 1, 1)
        end   = datetime(ref.year + 1, 1, 1) - timedelta(seconds=1)
    else:  # day（預設）
        start = datetime(ref.year, ref.month, ref.day)
        end   = start + timedelta(days=1) - timedelta(seconds=1)
    return start, end


@app_pos.route('/summary', methods=['GET'])
@jwt_required()
@require_role('admin', 'operator', 'cashier')
def sales_summary():
    """
    銷售報表
    ---
    tags:
      - POS
    security:
      - Bearer: []
    parameters:
      - in: query
        name: period
        type: string
        enum: [day, week, month, year]
        default: day
        description: "報表期間"
      - in: query
        name: date
        type: string
        description: "參考日期 YYYY-MM-DD（day/week 用）"
      - in: query
        name: month
        type: string
        description: "YYYY-MM（month 模式時優先使用）"
      - in: query
        name: year
        type: integer
        description: "YYYY（year 模式時優先使用）"
    responses:
      200:
        description: 成功，包含 summary + breakdown（非 day 模式）+ orders（day 模式）
    """
    period = request.args.get('period', 'day').lower()

    # ── 解析參考日期 ──────────────────────────────
    try:
        if period == 'month' and request.args.get('month'):
            ref = datetime.strptime(request.args.get('month') + '-01', '%Y-%m-%d')
        elif period == 'year' and request.args.get('year'):
            ref = datetime(int(request.args.get('year')), 1, 1)
        else:
            date_str = request.args.get('date', local_today_str('%Y-%m-%d'))
            ref      = datetime.strptime(date_str, '%Y-%m-%d')
    except (ValueError, TypeError):
        return jsonify({'success': False, 'message': '日期格式錯誤'}), 400

    # 期間以台灣日期計算，查詢時換成 UTC（DB 存 UTC）
    local_from, local_to = _period_range(period, ref)
    date_from, date_to = local_to_utc(local_from), local_to_utc(local_to)

    # ── 查詢統計 ──────────────────────────────────
    # [OPT] 改用 MongoDB aggregation（PosOrder.summary），不再撈全部訂單做 Python groupby
    stats = PosOrder.summary(date_from, date_to,
                             granularity='month' if period == 'year' else 'day',
                             status=PosOrderStatus.COMPLETED,
                             store_filter=get_store_filter())

    summary = {
        'period':         period,
        'date_from':      local_from.strftime('%Y-%m-%d'),
        'date_to':        local_to.strftime('%Y-%m-%d'),
        'total_orders':   stats['total_orders'],
        'total_amount':   stats['total_amount'],
        'total_discount': stats['total_discount'],
        'cash_total':     stats['cash_total'],
        'card_total':     stats['card_total'],
    }

    # [P10][P11] 每小時營業額（台灣時間）、品項排行、訂單類型分布
    summary.update(PosOrder.breakdown(date_from, date_to, status=PosOrderStatus.COMPLETED,
                                      store_filter=get_store_filter()))

    # ── 依期間決定明細格式 ────────────────────────
    if period == 'day':
        # 日模式：回傳個別訂單（僅單日資料，量小）
        summary['date']   = ref.strftime('%Y-%m-%d')
        summary['orders'] = PosOrder.find_all(date_from=date_from, date_to=date_to,
                                              status=PosOrderStatus.COMPLETED, limit=0,
                                              store_filter=get_store_filter())
    else:
        # 週/月模式：依日彙總；年模式：依月彙總（由 aggregation 分組完成）
        summary['breakdown'] = stats['breakdown']

    return jsonify({'success': True, 'data': summary})
