from datetime import datetime
from bson import ObjectId
import bcrypt
from src.mongo import get_db

# super_admin: 主帳號，無 store_ids，可見所有店家資料
# admin/operator/cashier/viewer: 店家帳號，帶 store_ids，僅見指定店家
ROLES = ['super_admin', 'admin', 'operator', 'cashier', 'viewer']

_UNSET = object()   # sentinel — 區分「未傳入」與「傳入 None / ''」

# JWT 即時失效：使用者文件的 token_version 放進 JWT claims（tv），每次請求比對；
# 改角色、改店家、改密碼、改模板、刪除帳號時遞增，已發出的 access／refresh token 立即失效。
# 目前版本快取在 Redis（TV_CACHE_TTL 秒），遞增時同步清除快取。
TV_CACHE_TTL = 300


def _tv_key(username: str) -> str:
    return f'user_tv:{username}'


def _forget_tv(usernames) -> None:
    try:
        from src.redis_client import get_redis
        r = get_redis()
        for u in usernames:
            r.delete(_tv_key(u))
    except Exception:   # noqa: BLE001 — Redis 故障時快取最多 TV_CACHE_TTL 秒後自然過期
        pass


class User:
    COLLECTION = 'users'

    @classmethod
    def _col(cls):
        return get_db()[cls.COLLECTION]

    @classmethod
    def _serialize(cls, u: dict) -> dict:
        doc = {'_id': str(u['_id'])}
        for k, v in u.items():
            if k == '_id':
                continue
            if k == 'template_id' and v:
                doc[k] = str(v)
            elif k == 'store_ids' and v:
                doc[k] = [str(oid) for oid in v]
            else:
                doc[k] = v
        if 'store_ids' not in doc:
            doc['store_ids'] = []
        return doc

    @classmethod
    def find_all(cls) -> list:
        return [cls._serialize(u)
                for u in cls._col().find({}, {'password': 0})]

    @classmethod
    def find_by_store(cls, store_id: str) -> list:
        return [cls._serialize(u)
                for u in cls._col().find(
                    {'store_ids': ObjectId(store_id)}, {'password': 0})]

    @classmethod
    def find_by_username(cls, username: str) -> dict:
        return cls._col().find_one({'username': username})

    @classmethod
    def create(cls, username: str, password: str, role: str = 'viewer',
               template_id: str = None, store_ids: list = None) -> str:
        hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt())
        doc = {
            'username':   username,
            'password':   hashed.decode(),
            'role':       role,
            'store_ids':  [ObjectId(sid) for sid in store_ids if sid] if store_ids else [],
            'created_at': datetime.utcnow(),
        }
        if template_id:
            doc['template_id'] = template_id
        result = cls._col().insert_one(doc)
        return str(result.inserted_id)

    @classmethod
    def update(cls, user_id: str, password: str = None, role: str = None,
               template_id=_UNSET, store_ids=_UNSET) -> bool:
        set_fields   = {}
        unset_fields = {}

        if password:
            set_fields['password'] = bcrypt.hashpw(
                password.encode(), bcrypt.gensalt()).decode()
        if role:
            set_fields['role'] = role

        if template_id is not _UNSET:
            if template_id:
                set_fields['template_id'] = template_id
            else:
                unset_fields['template_id'] = ''

        if store_ids is not _UNSET:
            set_fields['store_ids'] = [ObjectId(sid) for sid in store_ids if sid] if store_ids else []

        if not set_fields and not unset_fields:
            return False

        op = {}
        if set_fields:   op['$set']   = set_fields
        if unset_fields: op['$unset'] = unset_fields

        op['$inc'] = {'token_version': 1}   # 權限或密碼變更：已發出的 token 立即失效
        doc = cls._col().find_one_and_update({'_id': ObjectId(user_id)}, op, projection={'username': 1})
        if doc:
            _forget_tv([doc.get('username')])
        return doc is not None

    @classmethod
    def token_version(cls, username: str):
        """回傳目前 token_version；帳號不存在或已停用回 None（token 一律失效）"""
        import json
        r = None
        try:
            from src.redis_client import get_redis
            r = get_redis()
            raw = r.get(_tv_key(username))
            if raw is not None:
                v = json.loads(raw)
                return None if v is None else int(v)
        except Exception:   # noqa: BLE001
            r = None
        u = cls._col().find_one({'username': username}, {'token_version': 1, 'locked': 1})
        v = None if (not u or (u.get('locked') and username != '__guest__')) else int(u.get('token_version', 0))
        if r is not None:
            try:
                r.setex(_tv_key(username), TV_CACHE_TTL, json.dumps(v))
            except Exception:   # noqa: BLE001
                pass
        return v

    @classmethod
    def get_primary_store_id(cls, user_doc: dict) -> str | None:
        """回傳使用者第一個 store_id（相容舊邏輯需要單一 store 的情況）。"""
        ids = user_doc.get('store_ids', [])
        return str(ids[0]) if ids else None

    @classmethod
    def ensure_guest_user(cls) -> None:
        """啟動時確保 __guest__ 系統帳號存在（鎖定，不可刪除）。"""
        if cls._col().find_one({'username': '__guest__'}):
            return
        hashed = bcrypt.hashpw(b'__guest__', bcrypt.gensalt())
        cls._col().insert_one({
            'username':   '__guest__',
            'password':   hashed.decode(),
            'role':       'viewer',
            'locked':     True,
            'created_at': datetime.utcnow(),
        })

    @classmethod
    def delete(cls, user_id: str) -> bool:
        doc = cls._col().find_one({'_id': ObjectId(user_id)}, {'locked': 1})
        if doc and doc.get('locked'):
            return False
        full = cls._col().find_one({'_id': ObjectId(user_id)}, {'username': 1})
        result = cls._col().delete_one({'_id': ObjectId(user_id)})
        if full:
            _forget_tv([full.get('username')])
        return result.deleted_count > 0

    @classmethod
    def update_role_by_template(cls, template_id: str, role: str) -> int:
        """將所有指派此模板的使用者角色同步為 role，回傳更新筆數
        template_id 在 users collection 以字串儲存，直接用字串比對。
        """
        names = [u['username'] for u in cls._col().find({'template_id': str(template_id)}, {'username': 1})]
        result = cls._col().update_many(
            {'template_id': str(template_id)},
            {'$set': {'role': role}, '$inc': {'token_version': 1}}
        )
        _forget_tv(names)
        return result.modified_count

    @staticmethod
    def check_password(plain: str, hashed: str) -> bool:
        # [OPT] 防止 None / 格式錯誤的 hash 造成 500，驗證失敗一律回 False
        try:
            return bcrypt.checkpw(plain.encode(), hashed.encode())
        except (ValueError, TypeError, AttributeError):  # [OPT] AttributeError 涵蓋 hashed=None
            return False
