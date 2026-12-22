from flask import Flask, redirect, jsonify
from flasgger import Swagger
from flask_jwt_extended import JWTManager
from app.extensions import limiter
from app.auth.view import app_auth
from app.store.view import app_store
from app.user.view import app_user
from app.log.view import app_log
from app.analytics.view import app_analytics
from app.pos.view import app_pos
from app.delivery.view import app_delivery
from app.menu.view import app_menu
from app.settings.view import app_settings
from app.docs.view import app_docs
from app.customer_order.view import app_customer_order
from app.invoice.view import app_invoice
from src import FLASK_JSON_PATH, REDIS_HOST, REDIS_PORT, REDIS_PASSWORD, REDIS_DB, ENABLE_SWAGGER
from src.observability import init_observability  # [OPT-N2] 可觀測性
import json

app = Flask(__name__)
# Flask 2.3 起 JSON_AS_ASCII／JSON_SORT_KEYS 設定已移除，改設在 app.json：
# 中文直接輸出 UTF-8（不轉成 \uXXXX，回應較小），鍵排序維持原行為
app.json.ensure_ascii = False
app.json.sort_keys = True

# 部署在 nginx 反向代理後：讓 request.remote_addr 取 nginx 設定的 X-Forwarded-For 最後一段（真實用戶端 IP）。
# 沒有這行時所有請求的來源 IP 都是 nginx 容器，登入限流（10 次／分）會變成「全站共用」，
# 多位員工同時登入就被擋，攻擊者也能藉此鎖住所有人的登入。api 容器只 expose 給 nginx，不會被直接偽造。
from werkzeug.middleware.proxy_fix import ProxyFix
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

# ── 登入速率限制（Redis backend，跨 worker 共享計數）────
_redis_uri = (
    f"redis://:{REDIS_PASSWORD}@{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}"
    if REDIS_PASSWORD
    else f"redis://{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}"
)
app.config['RATELIMIT_STORAGE_URI'] = _redis_uri
limiter.init_app(app)

@app.errorhandler(429)
def ratelimit_handler(e):
    return jsonify({'success': False, 'message': '嘗試次數過多，請稍後再試'}), 429

template = {
    "swagger": "2.0",
    "info": {
        "title": "POS 收銀系統 API",
        "description": "POS API 文檔",
        "contact": {
            "email": "tom_li@appdet.com",
        },
        "version": "1.0.0"
    },
    "host": "127.0.0.1:5000",
    "basePath": "/",
    "schemes": ["http"],
    "operationId": "getmyData",
    "securityDefinitions": {
        "Bearer": {
            "type": "apiKey",
            "name": "Authorization",
            "in": "header",
            "description": "JWT token，格式: Bearer <token>"
        }
    }
}

# [SEC] /apidocs 對外公開等同送出完整 API 規格（路徑/參數/權限）給潛在攻擊者，
# 正式環境預設不註冊 Swagger 路由（ENABLE_SWAGGER 見 src/__init__.py）；
# 停用時 /apidocs、/apidocs/、/apispec_*.json 皆回應 Flask 預設 404，非僅前端隱藏。
swagger = Swagger(app, template=template) if ENABLE_SWAGGER else None
jwt = JWTManager(app)


@jwt.token_in_blocklist_loader
def _token_revoked(_jwt_header, jwt_payload) -> bool:
    """
    JWT 即時失效：claims 的 tv 與使用者目前的 token_version 不同（改角色、店家、密碼、刪除帳號）就拒絕。
    沒有 tv 的舊 token 視為版本 0（升級後不會把所有人登出）。
    """
    from src.models.user import User
    current = User.token_version(jwt_payload.get('sub'))
    return current is None or int(jwt_payload.get('tv', 0) or 0) != current


@jwt.revoked_token_loader
def _revoked_response(_jwt_header, _jwt_payload):
    return jsonify({'success': False, 'message': '登入狀態已失效（帳號權限或密碼已變更），請重新登入'}), 401


@app.route("/")
def status():
    if ENABLE_SWAGGER:
        return redirect('/apidocs/')
    return jsonify({'success': True, 'service': 'pos-api'})


@app.route("/healthz")
def healthz():
    """
    [N6] 容器健康檢查（docker compose healthcheck 用；nginx 不轉送此路徑，外部連不到）。
    MongoDB 連不上回 503；Redis 連不上只標示 degraded（點餐桌況會受影響，但收銀可用）。
    """
    from src.mongo import get_db
    from src.redis_client import get_redis
    checks = {}
    try:
        get_db().command('ping')
        checks['mongo'] = 'ok'
    except Exception:
        checks['mongo'] = 'down'
    try:
        get_redis().ping()
        checks['redis'] = 'ok'
    except Exception:
        checks['redis'] = 'down'
    ok = checks['mongo'] == 'ok'
    status = 'ok' if ok and checks['redis'] == 'ok' else ('degraded' if ok else 'down')
    resp = jsonify({'status': status, **checks})
    resp.headers['Cache-Control'] = 'no-store'
    return resp, (200 if ok else 503)


def _ensure_indexes():
    """在應用啟動時建立 MongoDB 複合索引。
    - unique 索引建立前先去重，避免舊資料導致啟動失敗。
    - 其餘索引用 try/except 隔離，單一失敗不影響其他索引或啟動。
    """
    import logging
    from pymongo import ASCENDING, DESCENDING
    from src.mongo import get_db
    _log = logging.getLogger(__name__)
    db = get_db()

    # ── 其他索引（冪等，失敗不中斷啟動）─────────────────
    _indexes = [
        ('pos_orders',      [('created_at', DESCENDING)],
         {'name': 'pos_created_at'}),
        # [D2] 原為 unique + sparse：複合 sparse 索引只要文件有任一欄位就收錄，
        # 掃碼點餐銷售（source='cust_order'、無 delivery_order_id）從第 2 筆起撞重複鍵，
        # 銷售紀錄靜默漏建。改為 partial：只對真的有 delivery_order_id 的文件做唯一限制。
        ('pos_orders',      [('delivery_order_id', ASCENDING), ('source', ASCENDING)],
         {'name': 'pos_delivery_order', 'unique': True,
          'partialFilterExpression': {'delivery_order_id': {'$type': 'string'}}}),
        # [D2] 掃碼點餐完成時建立銷售：同一張點單只能有一筆銷售
        ('pos_orders',      [('cust_order_id', ASCENDING)],
         {'name': 'pos_cust_order', 'unique': True,
          'partialFilterExpression': {'cust_order_id': {'$type': 'string'}}}),
        # POS 結帳冪等鍵：同一個 client_request_id 只能有一筆銷售（重送、雙分頁同時送出）
        ('pos_orders',      [('client_request_id', ASCENDING)],
         {'name': 'pos_client_request', 'unique': True,
          'partialFilterExpression': {'client_request_id': {'$type': 'string'}}}),
        # 收銀交班：一家店同時只能有一個營業中的班（共用錢櫃）
        ('pos_shifts',      [('store_id', ASCENDING)],
         {'name': 'pos_shift_open_store', 'unique': True,
          'partialFilterExpression': {'status': 'open'}}),
        ('pos_shifts',      [('store_id', ASCENDING), ('opened_at', DESCENDING)],
         {'name': 'pos_shift_store_time'}),
        ('customer_orders', [('order_date', ASCENDING), ('created_at', DESCENDING)],
         {'name': 'cust_order_date_time'}),
        # 顧客點餐頁每 5 秒輪詢 /my-orders（find_by_table：table_no + order_date，依 created_at 排序）
        ('customer_orders', [('table_no', ASCENDING), ('order_date', ASCENDING), ('created_at', ASCENDING)],
         {'name': 'cust_order_table_date'}),
        ('menus',           [('store_id', ASCENDING)],
         {'name': 'menus_store_id'}),
        ('pos_orders',      [('store_id', ASCENDING), ('created_at', DESCENDING)],
         {'name': 'pos_store_created_at'}),
        ('users',           [('store_ids', ASCENDING)],
         {'name': 'users_store_ids', 'sparse': True}),
        ('logs',            [('username', ASCENDING), ('created_at', DESCENDING)],
         {'name': 'logs_username_time'}),
        ('logs',            [('action', ASCENDING), ('created_at', DESCENDING)],
         {'name': 'logs_action_time'}),
        # pos: 依收銀員篩選銷售記錄
        ('pos_orders',      [('cashier', ASCENDING), ('created_at', DESCENDING)],
         {'name': 'pos_cashier_time'}),
        # customer_orders: 廚房看板依 status 篩選
        ('customer_orders', [('status', ASCENDING), ('created_at', DESCENDING)],
         {'name': 'cust_order_status_time'}),
        # [A5] 外送訂單：同平台同外部單號只能有一筆（webhook 重送與主動拉單同時發生時防重複建單）
        ('delivery_orders', [('platform', ASCENDING), ('external_order_id', ASCENDING)],
         {'name': 'delivery_platform_external', 'unique': True,
          'partialFilterExpression': {'external_order_id': {'$type': 'string', '$gt': ''}}}),
        ('delivery_orders', [('store_ref', ASCENDING), ('placed_at', DESCENDING)],
         {'name': 'delivery_store_placed'}),
        # [A3] 同一訂單同時只能有一張開立中／已開立的發票（error / voided 會移除此欄位）
        ('invoices',        [('active_order_id', ASCENDING)],
         {'name': 'invoices_active_order', 'unique': True, 'sparse': True}),
        # [A7] 常用查詢補索引
        ('invoices',        [('order_id', ASCENDING)],             {'name': 'invoices_order_id'}),
        ('invoices',        [('store_id', ASCENDING), ('created_at', DESCENDING)],
         {'name': 'invoices_store_time'}),
        ('delivery_mappings', [('platform', ASCENDING), ('external_product_id', ASCENDING)],
         {'name': 'delivery_mappings_external'}),
        ('logs',            [('created_at', DESCENDING)],          {'name': 'logs_created_at'}),
        # [OPT] stores.code
        ('stores',          [('code', ASCENDING)],
         {'name': 'stores_code'}),
    ]
    # [D2] 舊部署上的 pos_delivery_order 是 sparse 版本：同名不同選項 create_index 會失敗，
    # 舊的錯誤索引會被留下，故先移除再由下方重建（冪等：已是 partial 版本則不動）
    try:
        _old = db['pos_orders'].index_information().get('pos_delivery_order')
        if _old and _old.get('sparse'):
            db['pos_orders'].drop_index('pos_delivery_order')
            _log.info('已移除舊版 sparse 索引 pos_delivery_order，改建 partial 版本')
    except Exception as e:
        _log.error('pos_delivery_order 舊索引移除失敗：%s', e)

    for col_name, keys, kwargs in _indexes:
        try:
            db[col_name].create_index(keys, **kwargs)
        except Exception as e:
            _log.error('索引建立失敗 %s %s：%s', col_name, kwargs.get('name'), e)

    # [OPT] 補缺失唯一索引：users.username、system_settings.key。
    #       若既有重複資料導致 unique 建立失敗，log 警告並降級為非 unique 索引，不中斷啟動。
    _unique_indexes = [
        ('users',    [('username', ASCENDING)], 'users_username_unique'),
        # [A7] 系統設定以 key 查詢，key 應唯一
        ('system_settings', [('key', ASCENDING)], 'system_settings_key_unique'),
    ]
    for col_name, keys, idx_name in _unique_indexes:
        try:
            db[col_name].create_index(keys, unique=True, name=idx_name)
        except Exception as e:
            _log.warning('唯一索引建立失敗（可能有重複資料），降級為非 unique %s %s：%s',
                         col_name, idx_name, e)
            try:
                db[col_name].create_index(keys, name=idx_name + '_nonunique')
            except Exception as e2:
                _log.error('索引建立失敗 %s %s：%s', col_name, idx_name, e2)

    # ── 舊 users.store_id → store_ids 陣列遷移（冪等）────
    try:
        # 找出還有舊 store_id 欄位的 user（不論是否已有 store_ids）
        old_users = list(db['users'].find({'store_id': {'$exists': True}}))
        for u in old_users:
            old_sid = u.get('store_id')
            existing = u.get('store_ids', [])
            if old_sid and old_sid not in existing:
                existing.insert(0, old_sid)
            db['users'].update_one(
                {'_id': u['_id']},
                {'$set': {'store_ids': existing}, '$unset': {'store_id': ''}},
            )
        if old_users:
            _log.info('users store_id → store_ids 遷移完成，共 %d 筆', len(old_users))
    except Exception as e:
        _log.error('users store_id 遷移失敗：%s', e)

    # ── 補無 store_ids 欄位的舊 users（冪等）─────────────
    try:
        r = db['users'].update_many(
            {'store_ids': {'$exists': False}},
            {'$set': {'store_ids': []}},
        )
        if r.modified_count:
            _log.info('補充 users.store_ids=[] 共 %d 筆', r.modified_count)
    except Exception as e:
        _log.error('users store_ids 補欄位失敗：%s', e)


def _seed_defaults():
    """建立預設店家角色模板（總代理、店家）及預設總代理。"""
    import logging
    _log = logging.getLogger(__name__)
    try:
        from src.models.store_role import StoreRole
        from src.models.store import Store
        from src.models.menu import Menu
        from src.mongo import get_db
        db = get_db()
        # ── 舊名稱遷移（冪等）：總店→總代理、分店→店家 ──────────
        for old_name, new_name in (('總店', '總代理'), ('分店', '店家')):
            r = db['store_roles'].update_one(
                {'name': old_name},
                {'$set': {'name': new_name}},
            )
            if r.modified_count:
                _log.info('store_roles 角色模板重命名：%s → %s', old_name, new_name)
        role_ids = StoreRole.ensure_defaults()
        if db['stores'].count_documents({}) == 0:
            main_role_id = role_ids.get('總代理')
            store_id = Store.create(name='總代理', store_role_id=main_role_id)
            Menu.create(name='總代理', store_id=store_id)
            _log.info('已建立預設總代理及預設角色模板')
            # ── 遷移舊版全域 delivery_settings（store_ref: null）到新店家 ──
            try:
                from bson import ObjectId as BsonObjId
                migrated = db['delivery_settings'].update_many(
                    {'$or': [{'store_ref': None}, {'store_ref': {'$exists': False}}]},
                    {'$set': {'store_ref': BsonObjId(store_id)}},
                )
                if migrated.modified_count:
                    _log.info('delivery_settings 遷移：%d 筆全域設定 → store=%s',
                              migrated.modified_count, store_id)
            except Exception as _me:
                _log.warning('delivery_settings 遷移失敗：%s', _me)
    except Exception as e:
        _log.error('_seed_defaults 失敗：%s', e)


def create_app(config_object=None):
    init_observability(app)  # [OPT-N2] request-id / 結構化日誌 / 慢請求 / Sentry(選配)
    from src.models.user import User
    User.ensure_guest_user()
    _ensure_indexes()
    _seed_defaults()

    # ── API Blueprints（原始路徑，與 nginx proxy 規則一致）──────
    app.register_blueprint(blueprint=app_auth,           url_prefix='/auth')
    app.register_blueprint(blueprint=app_store,          url_prefix='/store')
    app.register_blueprint(blueprint=app_user,           url_prefix='/user')
    app.register_blueprint(blueprint=app_log,            url_prefix='/log')
    app.register_blueprint(blueprint=app_analytics,      url_prefix='/analytics')
    app.register_blueprint(blueprint=app_pos,            url_prefix='/pos')
    app.register_blueprint(blueprint=app_delivery,       url_prefix='/delivery')
    app.register_blueprint(blueprint=app_menu,           url_prefix='/menu')
    app.register_blueprint(blueprint=app_settings,       url_prefix='/settings')
    app.register_blueprint(blueprint=app_customer_order, url_prefix='/customer-order')
    app.register_blueprint(blueprint=app_invoice,        url_prefix='/invoice')
    app.register_blueprint(blueprint=app_docs,           url_prefix='/docs')
    if config_object:
        app.config.from_object(config_object)
    return app
