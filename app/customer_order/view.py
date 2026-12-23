"""
顧客訂單 Blueprint  /customer-order
公開（掃碼後）：
- GET  /menu              取得點單菜單（?t=QR_TOKEN），回傳共享 session_token
- GET  /session           驗證 session token（?token=SESSION_TOKEN）
- POST /                  顧客建立訂單（body.session_token）
- GET  /my-orders         本桌今日訂單（?token=SESSION_TOKEN，前端每 5 秒輪詢）

管理員操作：
- GET  /                  查詢訂單列表（需登入）
- GET  /active            待處理 + 處理中訂單（廚房用，需登入）
- GET  /stats             今日統計（需登入）
- POST /stream-ticket     簽發 SSE 一次性 ticket（需登入，header JWT）  # [REFACTOR]
- GET  /stream            SSE 廚房訂單推送（?ticket= 一次性 ticket；舊 ?token=JWT deprecated）
- GET  /<oid>             取得單筆訂單（需登入）
- PUT  /<oid>/status      更新訂單狀態（operator+；完成/取消時自動關閉桌況）
- DELETE /session/<table_no>  手動關閉桌況 session（admin）

QR Token 管理：
- GET  /tokens            取得 QR Token 清單與設定（admin）
- POST /tokens/refresh    手動刷新所有 QR Token（admin）
- PUT  /tokens/tables     更新桌位清單（admin）
"""
import time
import json
import logging
import secrets
import hashlib
from datetime import datetime, timedelta, timezone
from flask import Blueprint, request, jsonify, Response, stream_with_context
from src.permissions import isolation, store_scoped  # 店家隔離標記
from flask_jwt_extended import (
    jwt_required, get_jwt_identity, verify_jwt_in_request,
    decode_token, get_jwt,
)
from src.models.customer_order import CustomerOrder, ORDER_STATUS_LABEL
# [REFACTOR] 狀態常數與轉移表改由 src/constants.py 統一管理
from src.constants import CustomerOrderStatus
# [REFACTOR] pydantic 驗證層
from src.schemas.base import validate_payload
from src.schemas.domain import CustomerOrderCreate
from src.models.table_session import TableSession
# [REFACTOR] SSE 一次性 ticket（Redis），避免 JWT 進入 nginx access log
from src.models.sse_ticket import SseTicket
from src.models.menu import Menu
from src.models.settings import SystemSettings
from src.cache import cached_json  # [OPT-N3] 菜單 payload Redis 快取
from src.models.log import Log
from app.extensions import limiter
from src.permissions import (require_role, require_hq, get_store_filter, get_current_store_id,
                             store_filter_from_claims)

# [D5] 廚房 SSE：每 2 秒檢查資料；資料沒變時每 15 秒送一次心跳註解（': ping'）。
# 每條 SSE 連線佔用一條 gunicorn 執行緒，心跳讓斷線可被偵測、釋放執行緒。
# 顧客點餐頁已改為輪詢 /my-orders，不再佔用長連線。
SSE_POLL_SECONDS = 2
SSE_HEARTBEAT_SECONDS = 15

app_customer_order = Blueprint('app_customer_order', __name__)
logger = logging.getLogger(__name__)


# ── QR Token 工具函式 ─────────────────────────────

def _get_ttl_hours() -> int:
    """回傳 TTL 小時數，0 表示停用（不自動刷新 / 不檢查到期）。"""
    return max(0, int(SystemSettings.get('qr_token_ttl_hours', 0) or 0))


def _validate_qr_token(token: str):
    """
    驗證 QR token，回傳 (table_no, label)。
    - 系統未啟用 token 模式（table_tokens 為空）→ 回傳 (None, None)
    - token 無效或停用 → 拋出 ValueError
    - token 已過期    → 拋出 ValueError（僅 TTL 啟用時才檢查）
    """
    table_tokens = SystemSettings.get('table_tokens', {})
    if not table_tokens:
        return None, None  # token 模式未啟用，允許舊 ?table= 行為

    for table_no, info in table_tokens.items():
        if info.get('token') == token:
            if not info.get('enabled', True):
                raise ValueError('此桌位目前停用')
            expires_at_str = info.get('expires_at', '')
            if expires_at_str:
                expires_at = datetime.fromisoformat(expires_at_str.replace('Z', ''))
                if datetime.utcnow() > expires_at:
                    raise ValueError('QR 碼已過期，請洽服務人員重新掃描')
            return table_no, info.get('label', table_no)
    raise ValueError('無效的 QR 碼')


def _maybe_auto_refresh_tokens():
    """懶觸發：若距上次刷新已超過 TTL，自動重產全部 token。TTL=0 時停用。"""
    ttl_hours = _get_ttl_hours()
    if not ttl_hours:
        return  # TTL 已停用，不自動刷新

    last_refresh = SystemSettings.get('qr_token_last_refresh', '')
    if last_refresh:
        last_dt = datetime.fromisoformat(last_refresh.replace('Z', ''))
        if datetime.utcnow() < last_dt + timedelta(hours=ttl_hours):
            return  # 尚未到期

    table_tokens = SystemSettings.get('table_tokens', {})
    if not table_tokens:
        return

    # 到期時多個請求同時進來：用 Redis SET NX 鎖，只有一個請求重產 token，
    # 否則先拿到新 token 的客人會被後一個請求的重產立刻作廢
    try:
        from src.redis_client import get_redis
        if not get_redis().set('lock:qr_auto_refresh', '1', nx=True, ex=30):
            return
    except Exception:   # noqa: BLE001 — Redis 故障時照舊執行（單機時沒有競態問題）
        pass
    if SystemSettings.get('qr_token_last_refresh', '') != last_refresh:
        return   # 拿到鎖之前別的請求已經刷新過

    expires_at = (datetime.utcnow() + timedelta(hours=ttl_hours)).isoformat()
    new_tokens = {
        tn: {**info, 'token': secrets.token_urlsafe(24), 'expires_at': expires_at}
        for tn, info in table_tokens.items()
    }
    SystemSettings.set('table_tokens', new_tokens)
    SystemSettings.set('qr_token_last_refresh', datetime.utcnow().isoformat())


# ── 公開：取得點單菜單 ─────────────────────────────

# [OPT-N3] 菜單 payload 快取 TTL（秒）。菜單寫入端點會主動失效（app/menu/view.py）
CUST_MENU_CACHE_TTL = 60


def _load_active_menu(menu_id):
    """[OPT-N3] 快取 producer：讀取指定菜單，僅回傳啟用中菜單（否則 None，不快取）"""
    m = Menu.find_by_id(menu_id)
    if m and m.get('status', 1) == 1:
        return m
    return None


def _load_default_menu():
    """[OPT-N3] 快取 producer：fallback 第一個啟用菜單（無則 None，不快取）"""
    menus = Menu.find_all(status=1)
    if not menus:
        return None
    return Menu.find_by_id(menus[0]['_id'])


# 顧客端公開端點的 IP 限流（寬鬆：店內 Wi-Fi 多支手機共用同一個對外 IP）
PUBLIC_READ_LIMIT = "120 per minute"
MY_ORDERS_LIMIT   = "600 per minute"   # 每支手機每 5 秒輪詢一次 ≈ 12 次／分


@app_customer_order.route('/menu', methods=['GET'])
@limiter.limit(PUBLIC_READ_LIMIT)
def get_order_menu():
    """
    公開 API：取得顧客點單用菜單（不需登入）
    若系統已啟用 QR Token 模式，必須帶 ?t=TOKEN；驗證通過後回傳 table_no。
    """
    qr_token = request.args.get('t', '').strip()
    resolved_table = None
    resolved_label = None

    if qr_token:
        _maybe_auto_refresh_tokens()
        try:
            resolved_table, resolved_label = _validate_qr_token(qr_token)
        except ValueError as e:
            return jsonify({'success': False, 'message': str(e)}), 401
    else:
        # 無 token：若 token 模式已啟用則拒絕
        if SystemSettings.get('table_tokens', {}):
            return jsonify({'success': False, 'message': '請使用 QR Code 掃描進入'}), 401

    # 取得（或建立）此桌的共享 session token
    session_token = None
    if resolved_table:
        session_token = TableSession.get_or_create(
            resolved_table,
            table_label=resolved_label or resolved_table,
        )

    # [OPT-N3] 以下菜單 payload 為所有掃碼顧客共用的重讀取（menu 文件 + 格式化），
    #          以 Redis 快取 60 秒；上方 QR token 驗證與 session token 發放屬
    #          每請求狀態邏輯，每次照跑、不得快取。
    menu_id = request.args.get('menu_id') or SystemSettings.get('order_menu_id', '')
    m = None
    if menu_id:
        m = cached_json(
            f'cache:cust_menu:{menu_id}',
            CUST_MENU_CACHE_TTL,
            lambda: _load_active_menu(menu_id),
        )

    if not m:
        # fallback：第一個啟用菜單（同樣快取，key 固定為 default）
        m = cached_json(
            'cache:cust_menu:default',
            CUST_MENU_CACHE_TTL,
            _load_default_menu,
        )
    if not m:
        return jsonify({'success': False, 'message': '目前無可用菜單'}), 404

    resp = jsonify({
        'success': True, 'data': m,
        'table_no': resolved_table, 'table_label': resolved_label,
        'session_token': session_token,
    })
    resp.headers['Cache-Control'] = 'no-store'
    return resp



# ── 顧客訂單：以菜單重新計價 ──────────────────────
# 公開端點不能相信前端送來的 price／extra_price（可被改成 0 元），
# 一律以菜單上的品項單價與客製化加價重新計算，再存入訂單。
MAX_ITEM_QTY = 99


def _price_customer_items(menu: dict, raw_items: list):
    """
    回傳 (items, error_message)。items 為重新計價後、只保留必要欄位的品項：
    {item_id, item_name, qty, price（含加價單價）, customizations[{group_name, choice_name, extra_price}], note}
    """
    menu_items = {str(it.get('_id')): it for it in (menu.get('items') or [])}
    priced = []
    for idx, raw in enumerate(raw_items, start=1):
        mi = menu_items.get(str(raw.get('item_id') or ''))
        if not mi or int(mi.get('status', 1)) != 1:
            return None, f'第 {idx} 筆品項不在目前菜單或已停售，請重新整理菜單'
        qty = raw.get('qty', 0)
        if isinstance(qty, bool) or not isinstance(qty, (int, float)) or qty != int(qty) \
                or not (1 <= int(qty) <= MAX_ITEM_QTY):
            return None, f'第 {idx} 筆品項數量無效（1～{MAX_ITEM_QTY} 的整數）'

        groups = list(mi.get('applied_groups') or []) + list(mi.get('customizations') or [])
        by_id   = {str(g.get('_id')): g for g in groups if g.get('_id')}
        by_name = {(g.get('name') or ''): g for g in groups}
        custs = []
        for c in (raw.get('customizations') or []):
            if not isinstance(c, dict):
                return None, f'第 {idx} 筆品項客製化格式錯誤'
            grp = by_id.get(str(c.get('group_id') or '')) or by_name.get(c.get('group_name') or '')
            choice = None
            if grp:
                for ch in grp.get('choices') or []:
                    if (c.get('choice_id') and str(ch.get('_id')) == str(c['choice_id'])) \
                            or (not c.get('choice_id') and ch.get('name') == c.get('choice_name')):
                        choice = ch
                        break
            if not choice:
                return None, f'第 {idx} 筆品項的客製化選項已變更，請重新選擇'
            custs.append({
                'group_name':  grp.get('name', ''),
                'choice_name': choice.get('name', ''),
                'extra_price': float(choice.get('extra_price') or 0),
            })

        unit_price = float(mi.get('price') or 0) + sum(c['extra_price'] for c in custs)
        priced.append({
            'item_id':        str(mi['_id']),
            'item_name':      mi.get('name', ''),
            'qty':            int(qty),
            'price':          round(unit_price, 2),
            'customizations': custs,
            'note':           str(raw.get('note') or '')[:200],
        })
    return priced, None


# ── 公開：顧客建立訂單 ────────────────────────────
@app_customer_order.route('/', methods=['POST'])
@limiter.limit("30 per minute; 600 per hour")   # 公開端點，防止惡意灌單（以用戶端 IP 計）
@isolation('public', '顧客掃碼點餐：以 QR token／桌況 session 驗證，店家由菜單決定')
def create_order():
    """
    公開 API：顧客建立點餐訂單
    若攜帶有效 JWT，以帳號 identity 作識別；否則必須帶 table_no 或 qr_token。
    body: { qr_token, table_no, items, total, remark, menu_id }
    items: [{item_id, item_name, qty, price, customizations, note}]
    """
    # 嘗試取得 JWT identity（選用）
    customer_id = None
    jwt_claims  = {}
    try:
        verify_jwt_in_request(optional=True)
        customer_id = get_jwt_identity()
        if customer_id:
            jwt_claims = get_jwt()
    except Exception as e:
        logger.debug('optional JWT 驗證失敗（忽略，以匿名處理）: %s', e)  # [OPT] 補記錄，不再無聲吞例外
        pass

    data          = request.get_json(silent=True) or {}
    session_token = (data.get('session_token') or '').strip()
    qr_token      = (data.get('qr_token') or '').strip()
    table_no      = (data.get('table_no') or '').strip()
    items         = data.get('items', [])
    total         = data.get('total', 0)
    remark        = data.get('remark', '')
    menu_id       = data.get('menu_id', '')

    # 優先使用桌況 session token（掃碼後由 /menu 回傳）
    if session_token:
        session = TableSession.get_by_token(session_token)
        if not session:
            return jsonify({'success': False, 'message': '桌況已結束，請重新掃描 QR Code'}), 401
        table_no = session['table_no']
    # 舊版 guest JWT 相容
    elif customer_id == '__guest__':
        table_no = jwt_claims.get('table_no', '') or table_no
    elif qr_token:
        # 舊模式相容：body 帶 qr_token
        try:
            resolved, _ = _validate_qr_token(qr_token)
            if resolved:
                table_no = resolved
        except ValueError as e:
            return jsonify({'success': False, 'message': str(e)}), 401
    elif SystemSettings.get('table_tokens', {}):
        # Token 模式已啟用但未提供任何憑據
        if not customer_id:
            return jsonify({'success': False, 'message': '請使用 QR Code 掃描進入'}), 401

    # 一般已登入帳號（非 guest）
    if customer_id and customer_id != '__guest__':
        table_no = table_no or customer_id

    if not table_no:
        return jsonify({'success': False, 'message': '請登入或輸入桌號/姓名'}), 400
    if not isinstance(items, list):
        return jsonify({'success': False, 'message': '品項格式錯誤'}), 400
    if len(items) == 0:
        return jsonify({'success': False, 'message': '訂單不含品項'}), 400
    if len(items) > 50:
        return jsonify({'success': False, 'message': '單筆訂單品項不得超過 50 項'}), 400

    # 基本欄位驗證（型別／結構）
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            return jsonify({'success': False,
                            'message': f'第 {i+1} 筆品項格式錯誤'}), 400
    # [REFACTOR] pydantic 型別/結構防線
    _, _schema_err = validate_payload(CustomerOrderCreate, data, message='品項金額格式錯誤')
    if _schema_err:
        return _schema_err

    # 以菜單重新計價（不採用前端送來的價格）；分店由菜單決定
    menu = Menu.find_by_id(menu_id) if menu_id else _load_default_menu()
    if not menu or int(menu.get('status', 1)) != 1:
        return jsonify({'success': False, 'message': '菜單不存在或已停用，請重新整理'}), 400
    items, price_err = _price_customer_items(menu, items)
    if price_err:
        return jsonify({'success': False, 'message': price_err}), 400
    computed_total = round(sum(it['price'] * it['qty'] for it in items), 2)
    order_store_id = menu.get('store_id') or None
    menu_id = menu['_id']
    remark = str(remark or '')[:500]
    oid = CustomerOrder.create(
        table_no=table_no,
        items=items,
        total=computed_total,
        remark=remark,
        menu_id=menu_id,
        store_id=order_store_id,
    )
    order = CustomerOrder.find_by_id(oid)
    return jsonify({
        'success':  True,
        'order_id': oid,
        'order_no': order['order_no'],
    }), 201


# ── SSE：簽發一次性 ticket ────────────────────────
# [REFACTOR] 新端點：以一般 header JWT 換取 30 秒 TTL 一次性 ticket，
#            供 EventSource 以 ?ticket= 連 /stream，JWT 不再進入 query string
@app_customer_order.route('/stream-ticket', methods=['POST'])
@jwt_required()
@isolation('self', 'SSE ticket 帶登入者自己的 claims，訂閱端依 claims 過濾店家')
def create_stream_ticket():
    """簽發 SSE 一次性短效 ticket（TTL 30 秒，GETDEL 用過即失效）"""
    identity = get_jwt_identity()
    claims = get_jwt()
    ticket = SseTicket.issue(identity, claims={
        'role':      claims.get('role'),
        'store_ids': claims.get('store_ids', []),
    })
    return jsonify({'success': True, 'ticket': ticket})


# ── SSE：即時訂單推送 ─────────────────────────────
@app_customer_order.route('/stream', methods=['GET'])
def stream_orders():
    """
    SSE 推送廚房訂單（每 2 秒檢查，有變更才推送）
    [REFACTOR] 認證改為一次性 ticket：先 POST /stream-ticket 取 ticket，
    再以 ?ticket= 連線（EventSource 不支援自訂 header）。
    舊 ?token=JWT 路徑保留向下相容（deprecated，避免部署期間新舊前端不匹配）。
    """
    ticket = request.args.get('ticket', '')
    if ticket:
        # [REFACTOR] 一次性 ticket：GETDEL 取出即失效；無效/過期/重複使用 → 401
        ticket_data = SseTicket.consume(ticket)
        if not ticket_data:
            return jsonify({'success': False, 'message': '未授權'}), 401
        # [A2] 依 ticket 內的 role / store_ids 過濾：店家帳號只看本店訂單，總部看全部
        store_filter = store_filter_from_claims(ticket_data.get('claims') or ticket_data)
    elif request.args.get('token', ''):
        # [REFACTOR] deprecated：舊版 JWT query string 相容路徑，前端已改用 ticket，日後移除
        try:
            verify_jwt_in_request(locations=['query_string'])
        except Exception as e:
            logger.warning('SSE /stream JWT 驗證失敗: %s', e)  # [OPT] 補記錄，不再無聲吞例外
            return jsonify({'success': False, 'message': '未授權'}), 401
        store_filter = get_store_filter()
    else:
        return jsonify({'success': False, 'message': '未授權'}), 401

    def generate():
        last_hash = None
        last_write = time.monotonic()
        while True:
            try:
                orders = CustomerOrder.find_active(store_filter=store_filter)
                stats  = CustomerOrder.today_stats(store_filter=store_filter)
                payload = {'orders': orders, 'stats': stats}
                h = hashlib.md5(
                    json.dumps(payload, sort_keys=True, default=str).encode()
                ).hexdigest()
                if h != last_hash:
                    last_hash = h
                    last_write = time.monotonic()
                    yield f"data: {json.dumps(payload, default=str)}\n\n"
                elif time.monotonic() - last_write >= SSE_HEARTBEAT_SECONDS:
                    # [D5] 心跳：資料沒變也定期寫出，連線已斷時寫入會失敗而結束迴圈、釋放執行緒
                    last_write = time.monotonic()
                    yield ': ping\n\n'
                time.sleep(SSE_POLL_SECONDS)
            except GeneratorExit:
                break
            except Exception as e:
                logger.warning('廚房 SSE /stream 推播中斷: %s', e)  # [OPT] 補記錄，不再無聲吞例外
                break

    return Response(
        stream_with_context(generate()),
        content_type='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'X-Accel-Buffering': 'no',
            'Connection':  'keep-alive',
        },
    )


# ── 需登入：查詢訂單列表 ──────────────────────────
@app_customer_order.route('/', methods=['GET'])
@jwt_required()
def list_orders():
    """查詢訂單（可依 status / date 篩選）"""
    status = request.args.get('status', '')
    date   = request.args.get('date', '')
    try:
        limit = max(1, min(int(request.args.get('limit', 100)), 500))   # limit=0 在 pymongo 代表不限筆數，需擋下
    except (ValueError, TypeError):
        limit = 100
    data = CustomerOrder.find_all(
        status=status or None,
        date=date or None,
        limit=limit,
        store_filter=get_store_filter(),
        offset=max(0, request.args.get('offset', 0, type=int) or 0),   # [U3]
    )
    return jsonify({'success': True, 'data': data})


# ── 需登入：訂單列表的變更版本（後台輪詢用）──────────
@app_customer_order.route('/version', methods=['GET'])
@jwt_required()
@store_scoped
def orders_version():
    """
    回傳本店訂單的變更版本（筆數＋最後更新時間）。後台訂單頁每 10 秒只問這支，
    版本變了才重抓列表與統計（原本每 10 秒全量重抓最多 500 筆＋統計）。
    ---
    tags:
      - CustomerOrder
    security:
      - Bearer: []
    responses:
      200: {description: "{version}"}
    """
    from src.mongo import get_db
    col = get_db()['customer_orders']
    scope = get_store_filter()
    last = col.find_one(scope, {'updated_at': 1, 'created_at': 1}, sort=[('updated_at', -1)])
    stamp = ''
    if last:
        stamp = str(last.get('updated_at') or last.get('created_at') or '')
    version = f"{col.count_documents(scope)}:{stamp}"
    resp = jsonify({'success': True, 'version': version})
    resp.headers['Cache-Control'] = 'no-store'
    return resp


# ── 需登入：廚房用（待處理 + 處理中）────────────────
@app_customer_order.route('/active', methods=['GET'])
@jwt_required()
def active_orders():
    """取得待處理 + 處理中的訂單（廚房顯示，先進先出）"""
    data = CustomerOrder.find_active(store_filter=get_store_filter())
    return jsonify({'success': True, 'data': data})


# ── 需登入：今日統計 ──────────────────────────────
@app_customer_order.route('/stats', methods=['GET'])
@jwt_required()
def order_stats():
    """今日各狀態訂單數量與金額"""
    stats = CustomerOrder.today_stats(store_filter=get_store_filter())
    labeled = {
        ORDER_STATUS_LABEL.get(k, k): v
        for k, v in stats.items()
    }
    return jsonify({'success': True, 'data': labeled, 'raw': stats})


# ── 需登入：取得單筆訂單 ──────────────────────────
@app_customer_order.route('/<oid>', methods=['GET'])
@jwt_required()
@store_scoped
def get_order(oid):
    order = CustomerOrder.find_by_id(oid, store_filter=get_store_filter())
    if not order:
        return jsonify({'success': False, 'message': '訂單不存在'}), 404
    return jsonify({'success': True, 'data': order})


# ── 需登入：更新訂單狀態 ──────────────────────────
@app_customer_order.route('/<oid>/status', methods=['PUT', 'PATCH'])
@jwt_required()
@require_role('admin', 'operator')
@store_scoped
def update_order_status(oid):
    """
    更新訂單狀態
    body: { status: 'processing' | 'completed' | 'cancelled' }
    """
    data       = request.get_json(silent=True) or {}
    new_status = data.get('status', '')
    if not new_status:
        return jsonify({'success': False, 'message': '請提供 status'}), 400

    # Bug 1 fix: validate state-machine transition before persisting
    # [REFACTOR] 轉移表遷移至 CustomerOrderStatus.VALID_TRANSITIONS，改用 is_valid_transition()
    order = CustomerOrder.find_by_id(oid, store_filter=get_store_filter())
    if not order:
        return jsonify({'success': False, 'message': '訂單不存在'}), 404
    if not CustomerOrderStatus.is_valid_transition(order['status'], new_status):
        return jsonify({'success': False,
                        'message': f"不允許從 {order['status']} 轉換至 {new_status}"}), 400

    operator = get_jwt_identity()
    ok = CustomerOrder.update_status(oid, new_status, operator)
    if not ok:
        return jsonify({'success': False, 'message': '訂單不存在或狀態無效'}), 404

    order = CustomerOrder.find_by_id(oid)
    status = new_status
    Log.create(operator, '更新顧客訂單狀態',
               f"order={order['order_no']} status={status}")

    # 訂單完成時自動建立 POS 銷售記錄
    if status == CustomerOrderStatus.COMPLETED:
        try:
            from src.models.pos import PosOrder
            PosOrder.create_from_cust_order(order, operator)
        except Exception:
            # Bug 2 fix: log the failure visibly instead of swallowing it
            logger.exception(
                'PosOrder.create_from_cust_order failed for order %s — '
                'POS record was NOT created but order status is already completed',
                order.get('order_no', oid),
            )

    # 結帳或取消 → 關閉桌況 session（通知顧客端 SSE）
    if status in (CustomerOrderStatus.COMPLETED, CustomerOrderStatus.CANCELLED) and order and order.get('table_no'):
        table_no = order['table_no']
        try:
            TableSession.close(table_no)
        except Exception as e:
            logger.warning('TableSession.close failed for %s: %s', table_no, e)

    return jsonify({'success': True})


# ── 公開：顧客查詢 session 狀態 ──────────────────
@app_customer_order.route('/session', methods=['GET'])
@limiter.limit(PUBLIC_READ_LIMIT)
def get_session():
    """
    公開 API：驗證桌況 session token 是否有效，回傳桌位資訊。
    ?token=SESSION_TOKEN
    """
    raw_token = request.args.get('token', '').strip()
    session = TableSession.get_by_token(raw_token) if raw_token else None
    if not session:
        return jsonify({'success': False, 'message': '桌況已結束，請重新掃描 QR Code'}), 401
    return jsonify({'success': True, 'data': {
        'table_no':    session['table_no'],
        'table_label': session['table_label'],
        'expires_at':  session.get('expires_at'),
    }})


# ── 公開：顧客查詢本桌訂單（輪詢）────────────────────
# 原為 SSE 長連線 /customer-stream：每支客人手機固定佔一條 gunicorn 執行緒（1 vCPU 共 8 條），
# 約 7 桌同時開著點餐頁就會讓後台與 POS 請求排隊。改為前端每 5 秒呼叫一次的短請求，
# 執行緒用完即釋放；資料沒變時只回 {unchanged: true}，省流量。
@app_customer_order.route('/my-orders', methods=['GET'])
@limiter.limit(MY_ORDERS_LIMIT)
def customer_my_orders():
    """
    公開 API：顧客查詢本桌今日訂單（?token=SESSION_TOKEN&v=上次的 version）
    回傳：
      {closed: true}                               — 桌況已結束（結帳／取消／管理員關閉）或 token 無效
      {closed: false, unchanged: true, version}   — 與上次相同
      {closed: false, orders, table_no, version}  — 有變更
    一律回 200（不用 401，避免前端 axios 攔截器把顧客導去登入頁）
    """
    raw_token = request.args.get('token', '').strip()
    session = TableSession.get_by_token(raw_token) if raw_token else None
    if not session:
        resp = jsonify({'success': True, 'closed': True})
    else:
        table_no = session['table_no']
        # 版本＝本桌今日訂單筆數＋最後更新時間（只讀兩個欄位；原本每次撈整份訂單再 md5）
        version = CustomerOrder.table_version(table_no)
        if request.args.get('v', '') == version:
            resp = jsonify({'success': True, 'closed': False, 'unchanged': True, 'version': version})
        else:
            orders = CustomerOrder.find_by_table(table_no)
            resp = jsonify({'success': True, 'closed': False, 'orders': orders,
                            'table_no': table_no, 'version': version})
    resp.headers['Cache-Control'] = 'no-store'
    return resp


# ── Admin：手動關閉桌況 session ───────────────────
@app_customer_order.route('/session/<table_no>', methods=['DELETE'])
@jwt_required()
@require_role('operator')
@isolation('shared', '桌號與 QR token 目前全系統共用（待決 Q11）')
def close_table_session(table_no):
    """
    管理員手動關閉桌況（會觸發顧客端 SSE session_closed 事件）
    """
    closed = TableSession.close(table_no)
    operator = get_jwt_identity()
    Log.create(operator, '關閉桌況 session', f'table={table_no}')
    return jsonify({'success': True, 'closed': closed})


# ── Admin：取得 QR Token 清單與設定 ──────────────
@app_customer_order.route('/tokens', methods=['GET'])
@jwt_required()
@require_role('admin')
@require_hq   # [SEC] QR 桌號 token 全系統共用，限總部
def get_qr_tokens():
    """取得所有桌位 token、TTL 設定與上次刷新時間，附帶各桌目前 session 狀態"""
    tokens      = SystemSettings.get('table_tokens', {})
    ttl_hours   = _get_ttl_hours()
    last_refresh = SystemSettings.get('qr_token_last_refresh', '')

    sessions = {}
    for table_no in tokens:
        sess = TableSession.get_by_table(table_no)
        if sess:
            sessions[table_no] = {
                'active':      True,
                'created_at':  sess.get('created_at'),
                'expires_at':  sess.get('expires_at'),
                'table_label': sess.get('table_label'),
            }
        else:
            sessions[table_no] = {'active': False}

    base_url = SystemSettings.get('qr_order_base_url', '')
    return jsonify({'success': True, 'data': {
        'tokens':       tokens,
        'ttl_hours':    ttl_hours,
        'last_refresh': last_refresh,
        'sessions':     sessions,
        'base_url':     base_url,
    }})


# ── Admin：手動刷新所有 QR Token ─────────────────
@app_customer_order.route('/tokens/refresh', methods=['POST'])
@jwt_required()
@require_role('admin')
@require_hq   # [SEC] QR 桌號 token 全系統共用，限總部
def refresh_qr_tokens():
    """
    重產所有桌位 token，可同時更新 TTL。
    body（選填）: { ttl_hours: int }
    """
    data = request.get_json(silent=True) or {}
    if 'ttl_hours' in data:
        try:
            ttl = max(0, min(int(data['ttl_hours']), 24 * 365))
        except (TypeError, ValueError):   # 原本直接 int()，收到非數字回 500
            return jsonify({'success': False, 'message': 'ttl_hours 需為整數（0＝不自動刷新）'}), 400
        SystemSettings.set('qr_token_ttl_hours', ttl)  # 0 = 停用

    ttl_hours    = _get_ttl_hours()
    table_tokens = SystemSettings.get('table_tokens', {})
    expires_at   = (datetime.utcnow() + timedelta(hours=ttl_hours)).isoformat() if ttl_hours else ''

    new_tokens = {
        tn: {**info, 'token': secrets.token_urlsafe(24), 'expires_at': expires_at}
        for tn, info in table_tokens.items()
    }
    now = datetime.utcnow().isoformat()
    SystemSettings.set('table_tokens', new_tokens)
    SystemSettings.set('qr_token_last_refresh', now)

    operator = get_jwt_identity()
    Log.create(operator, '刷新 QR Token',
               f'共 {len(new_tokens)} 桌位，TTL={ttl_hours}h')
    return jsonify({'success': True, 'data': {
        'tokens':        new_tokens,
        'ttl_hours':     ttl_hours,
        'last_refresh':  now,
    }})


# ── Admin：更新桌位清單 ───────────────────────────
@app_customer_order.route('/tokens/tables', methods=['PUT'])
@jwt_required()
@require_role('admin')
@require_hq   # [SEC] QR 桌號 token 全系統共用，限總部
def update_qr_tables():
    """
    新增/修改/刪除/開關桌位。
    現有桌位保留 token，新桌位自動產生 token。
    body: { tables: [{table_no, label, enabled}] }
    """
    data   = request.get_json(silent=True) or {}
    tables = data.get('tables', [])

    base_url = (data.get('base_url') or '').strip()
    if base_url:
        SystemSettings.set('qr_order_base_url', base_url)

    current   = SystemSettings.get('table_tokens', {})
    ttl_hours = _get_ttl_hours()
    expires_at = (datetime.utcnow() + timedelta(hours=ttl_hours)).isoformat() if ttl_hours else ''

    # 計算已有的最大序號（用於自動生成 code）
    existing_codes = {info.get('code', '') for info in current.values() if info.get('code')}

    new_tokens = {}
    seq = 1
    for t in tables:
        table_no = (t.get('table_no') or '').strip()
        if not table_no:
            continue
        existing = current.get(table_no, {})

        # code：前端有傳就用前端的，否則沿用舊值，再否則自動生成
        code = (t.get('code') or '').strip() or existing.get('code', '')
        if not code:
            while f'T-{seq:03d}' in existing_codes:
                seq += 1
            code = f'T-{seq:03d}'
            existing_codes.add(code)
            seq += 1

        new_tokens[table_no] = {
            'label':      t.get('label', table_no),
            'enabled':    t.get('enabled', True),
            'code':       code,
            'token':      existing.get('token') or secrets.token_urlsafe(24),
            'expires_at': '' if not ttl_hours else (existing.get('expires_at') or expires_at),
        }

    SystemSettings.set('table_tokens', new_tokens)
    operator = get_jwt_identity()
    Log.create(operator, '更新 QR 桌位清單', f'共 {len(new_tokens)} 桌位')
    return jsonify({'success': True, 'data': new_tokens})
