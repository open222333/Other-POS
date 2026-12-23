from flask import Blueprint, request, jsonify
from src.permissions import store_scoped  # 店家隔離標記
from flask_jwt_extended import jwt_required, get_jwt_identity
from bson import ObjectId
from bson.errors import InvalidId
from src.models.user import User, ROLES, password_error
from src.models._serialize import parse_oid
from src.models.user_template import UserTemplate
from src.permissions import (require_role, require_hq, can_assign_role, can_manage_store_ids,
                             is_hq)

app_user = Blueprint('app_user', __name__)


# ═══════════════════════════════════════════
#  使用者管理
# ═══════════════════════════════════════════

@app_user.route('/', methods=['GET'])
@jwt_required()
@require_role('admin')
def list_users():
    users = User.find_all()
    if not is_hq():   # [SEC] 店家帳號只看得到綁定店家全在自己範圍內的帳號
        users = [u for u in users if can_manage_store_ids(u.get('store_ids'))]
    return jsonify({'success': True, 'data': users})


def _target_manageable(oid) -> bool:
    """[SEC] 目標帳號是否在呼叫者可管理範圍內（他店／總部帳號對店家帳號一律視為不存在）"""
    doc = User._col().find_one({'_id': oid}, {'store_ids': 1})
    return bool(doc) and can_manage_store_ids([str(s) for s in doc.get('store_ids') or []])


@app_user.route('/', methods=['POST'])
@jwt_required()
@require_role('admin')
@store_scoped
def create_user():
    data = request.get_json()
    if not data:
        return jsonify({'success': False, 'message': '缺少請求參數'}), 400

    username    = data.get('username', '').strip()
    password    = data.get('password', '')
    template_id = data.get('template_id', '') or None
    raw_sids    = data.get('store_ids', [])
    store_ids   = [s for s in (raw_sids if isinstance(raw_sids, list) else []) if s]

    if not username or not password:
        return jsonify({'success': False, 'message': 'username 或 password 不得為空'}), 400
    if password_error(password):
        return jsonify({'success': False, 'message': password_error(password)}), 400

    if not template_id:
        return jsonify({'success': False, 'message': '請指定使用者模板（template_id）'}), 400

    # 從模板取得角色
    tmpl = UserTemplate.find_by_id(template_id)
    if not tmpl:
        return jsonify({'success': False, 'message': '使用者模板不存在'}), 404
    role = tmpl.get('role', 'viewer')
    # [SEC] 不能建立比自己高的角色；店家帳號只能建立綁在自己店家的帳號（不綁店＝總部權限）
    if not can_assign_role(role):
        return jsonify({'success': False, 'message': '不能建立比自己權限高的帳號'}), 403
    if not can_manage_store_ids(store_ids):
        return jsonify({'success': False, 'message': '只能建立綁定自己店家的帳號'}), 403

    if User.find_by_username(username):
        return jsonify({'success': False, 'message': '使用者已存在'}), 409

    for sid in store_ids:
        if parse_oid(sid) is None:
            return jsonify({'success': False, 'message': f'store_id 格式無效: {sid}'}), 400

    user_id = User.create(username, password, role=role, template_id=template_id, store_ids=store_ids)
    return jsonify({'success': True, 'id': user_id}), 201


@app_user.route('/<user_id>', methods=['PUT'])
@jwt_required()
@require_role('admin')
@store_scoped
def update_user(user_id):
    data = request.get_json()
    if not data:
        return jsonify({'success': False, 'message': '缺少請求參數'}), 400

    # 系統鎖定帳號不可修改
    oid = parse_oid(user_id)
    if oid is None:
        return jsonify({'success': False, 'message': '無效的使用者 ID 格式'}), 400
    target = User._col().find_one({'_id': oid}, {'username': 1, 'locked': 1})
    if target and target.get('locked'):
        return jsonify({'success': False, 'message': f'系統帳號「{target["username"]}」不可修改'}), 403
    if not _target_manageable(oid):
        return jsonify({'success': False, 'message': '使用者不存在'}), 404

    password = data.get('password') or None
    if password and password_error(password):
        return jsonify({'success': False, 'message': password_error(password)}), 400
    role     = None  # 角色由模板決定，不接受直接設定

    # template_id: 有傳入（含空字串）才處理，不傳入則跳過
    from src.models.user import _UNSET
    if 'template_id' in data:
        template_id = data['template_id'] or None   # '' → None（清除模板）
    else:
        template_id = _UNSET

    if 'store_ids' in data:
        raw = data['store_ids']
        store_ids = [s for s in (raw if isinstance(raw, list) else []) if s]
    else:
        store_ids = _UNSET

    # 若指定了新模板，同步角色
    if template_id is not _UNSET and template_id:
        tmpl = UserTemplate.find_by_id(str(template_id))
        if not tmpl:
            return jsonify({'success': False, 'message': '使用者模板不存在'}), 404
        role = tmpl.get('role')
        if not can_assign_role(role):
            return jsonify({'success': False, 'message': '不能指派比自己權限高的角色'}), 403
    if store_ids is not _UNSET and not can_manage_store_ids(store_ids):
        return jsonify({'success': False, 'message': '只能指派自己範圍內的店家'}), 403

    if not password and template_id is _UNSET and store_ids is _UNSET:
        return jsonify({'success': False, 'message': '請提供至少一個更新欄位'}), 400

    if not User.update(user_id, password=password, role=role, template_id=template_id, store_ids=store_ids):
        return jsonify({'success': False, 'message': '使用者不存在'}), 404

    return jsonify({'success': True})


@app_user.route('/<user_id>', methods=['DELETE'])
@jwt_required()
@require_role('admin')
@store_scoped
def delete_user(user_id):
    current = get_jwt_identity()
    user = User.find_by_username(current)
    if user and str(user['_id']) == user_id:
        return jsonify({'success': False, 'message': '無法刪除自己的帳號'}), 400

    # 系統鎖定帳號不可刪除
    oid = parse_oid(user_id)
    if oid is None:
        return jsonify({'success': False, 'message': '無效的使用者 ID 格式'}), 400
    target = User._col().find_one({'_id': oid}, {'username': 1, 'locked': 1})
    if target and target.get('locked'):
        return jsonify({'success': False, 'message': f'系統帳號「{target["username"]}」不可刪除'}), 403
    if not _target_manageable(oid):
        return jsonify({'success': False, 'message': '使用者不存在'}), 404

    if not User.delete(user_id):
        return jsonify({'success': False, 'message': '使用者不存在'}), 404

    return jsonify({'success': True})


# ═══════════════════════════════════════════
#  使用者模板 CRUD
# ═══════════════════════════════════════════

@app_user.route('/templates/', methods=['GET'])
@jwt_required()
@require_role('admin')
def list_templates():
    """列出所有使用者模板"""
    return jsonify({'success': True, 'data': UserTemplate.find_all()})


@app_user.route('/templates/', methods=['POST'])
@jwt_required()
@require_role('admin')
@require_hq   # [SEC] 模板全店共用，改角色會同步到所有店家的帳號
def create_template():
    """新增使用者模板"""
    data = request.get_json(silent=True) or {}
    name = data.get('name', '').strip()
    if not name:
        return jsonify({'success': False, 'message': '模板名稱不得為空'}), 400

    role = data.get('role', 'viewer')
    if role not in ROLES:
        return jsonify({'success': False, 'message': f'無效的角色，可用值：{", ".join(ROLES)}'}), 400
    if not can_assign_role(role):
        return jsonify({'success': False, 'message': '不能建立比自己權限高的模板'}), 403

    tid = UserTemplate.create(
        name=name,
        role=role,
        description=data.get('description', ''),
        pages_enabled=data.get('pages_enabled') or {},
    )
    return jsonify({'success': True, 'id': tid}), 201


@app_user.route('/templates/<tid>', methods=['PUT'])
@jwt_required()
@require_role('admin')
@require_hq   # [SEC] 模板全店共用，改角色會同步到所有店家的帳號
def update_template(tid):
    """更新使用者模板；若角色有變更，自動同步所有指派此模板的使用者"""
    data = request.get_json(silent=True) or {}
    name          = data.get('name')
    description   = data.get('description')
    role          = data.get('role')
    pages_enabled = data.get('pages_enabled')

    if name is not None:
        name = name.strip()
        if not name:
            return jsonify({'success': False, 'message': '模板名稱不得為空'}), 400

    if role is not None and role not in ROLES:
        return jsonify({'success': False, 'message': f'無效的角色，可用值：{", ".join(ROLES)}'}), 400
    if role is not None and not can_assign_role(role):
        return jsonify({'success': False, 'message': '不能指派比自己權限高的角色'}), 403

    if name is None and description is None and role is None and pages_enabled is None:
        return jsonify({'success': False, 'message': '請提供至少一個更新欄位'}), 400

    if not UserTemplate.update(tid, name=name, description=description,
                               role=role, pages_enabled=pages_enabled):
        return jsonify({'success': False, 'message': '模板不存在'}), 404

    # 角色有變更 → 同步所有持有此模板的使用者
    if role is not None:
        updated = User.update_role_by_template(tid, role)
        return jsonify({'success': True, 'synced_users': updated})

    return jsonify({'success': True})


@app_user.route('/templates/<tid>', methods=['DELETE'])
@jwt_required()
@require_role('admin')
@require_hq   # [SEC] 模板全店共用，改角色會同步到所有店家的帳號
def delete_template(tid):
    """刪除使用者模板（系統預設模板不可刪除）"""
    result = UserTemplate.delete(tid)
    if result == 'system':
        return jsonify({'success': False, 'message': '系統預設模板不可刪除'}), 403
    if result == 'not_found':
        return jsonify({'success': False, 'message': '模板不存在'}), 404
    return jsonify({'success': True})
