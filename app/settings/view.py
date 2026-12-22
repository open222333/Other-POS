"""
系統設定 Blueprint  /settings
"""
from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity
from src.models.settings import SystemSettings
from src.models.log import Log
from src.permissions import require_role, require_hq

app_settings = Blueprint('app_settings', __name__)

ALLOWED_SETTINGS_KEYS = {
    'pos_default_menu_id', 'pos_default_store_id', 'pos_discount_presets',
    'pos_idle_lock_minutes',
    'log_retention_days', 'log_last_cleanup_at',
    'pos_payment_methods', 'table_tokens', 'qr_token_ttl_hours',
    'qr_token_last_refresh', 'qr_order_base_url',
    'admin_theme', 'admin_dark', 'admin_custom_theme',
}

# [SEC] GET /settings/ 只輸出這些 key。原本 get_all() 原樣輸出，任何登入帳號（含收銀員、他店帳號）
# 都讀得到 linepay_settings／zpay_settings／invoice_settings* 的金鑰與全部桌號的 QR token。
# 金鑰只能走各自已遮罩的專用端點；QR token 只走 /customer-order/tokens（admin）。
READABLE_SETTINGS_KEYS = ALLOWED_SETTINGS_KEYS - {'table_tokens', 'qr_token_last_refresh'}


@app_settings.route('/', methods=['GET'])
@jwt_required()
def get_settings():
    """
    取得系統設定（只含一般設定；金鑰與 QR token 不在此輸出）
    ---
    tags:
      - Settings
    security:
      - Bearer: []
    responses:
      200:
        description: "成功，回傳 {key: value} 字典"  # [OPT] 加引號修復 flasgger YAML 解析（原致 /apispec_1.json 500）
    """
    data = {k: v for k, v in SystemSettings.get_all().items() if k in READABLE_SETTINGS_KEYS}
    return jsonify({'success': True, 'data': data})


@app_settings.route('/', methods=['PUT'])
@jwt_required()
@require_role('admin')
@require_hq   # [SEC] 全系統共用設定，限總部（CLAUDE.md 多店家硬規則）
def update_settings():
    """
    批次更新系統設定（僅限 admin）
    ---
    tags:
      - Settings
    security:
      - Bearer: []
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          description: "任意 {key: value} 鍵值對"
          example:
            pos_default_menu_id: "64abc123..."
    responses:
      200:
        description: 儲存成功
      400:
        description: 無內容
    """
    data = request.get_json(silent=True) or {}
    if not data:
        return jsonify({'success': False, 'message': '無設定內容'}), 400

    data = {k: v for k, v in data.items() if k in ALLOWED_SETTINGS_KEYS}
    if 'pos_idle_lock_minutes' in data:
        try:
            data['pos_idle_lock_minutes'] = max(0, min(int(data['pos_idle_lock_minutes']), 240))
        except (TypeError, ValueError):
            return jsonify({'success': False, 'message': '閒置自動登出分鐘數需為整數（0＝不自動登出）'}), 400
    if not data:
        return jsonify({'success': False, 'message': '無有效的設定鍵值'}), 400

    SystemSettings.set_many(data)
    Log.create(get_jwt_identity(), '更新系統設定',
               ', '.join(f'{k}={v}' for k, v in data.items()))
    return jsonify({'success': True})
