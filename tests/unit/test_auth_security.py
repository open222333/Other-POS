"""JWT 即時失效（token_version）與帳號層級登入鎖定"""
from bson import ObjectId


def _login(client, username, password):
    return client.post('/auth/login', json={'username': username, 'password': password, 'remember_me': True})


def _hdr(tok):
    return {'Authorization': f'Bearer {tok}'}


def test_store_change_revokes_existing_token(client, make_user, admin_headers, db):
    from tests.unit.helpers import create_store
    sa, sb = create_store(name='A'), create_store(name='B')
    u = make_user(role='cashier', store_ids=[sa])
    tok = _login(client, u['username'], u['password']).get_json()['token']
    assert client.get('/auth/me', headers=_hdr(tok)).status_code == 200
    uid = str(db['users'].find_one({'username': u['username']})['_id'])
    assert client.put(f'/user/{uid}', headers=admin_headers, json={'store_ids': [sb]}).status_code == 200
    r = client.get('/auth/me', headers=_hdr(tok))                 # 移除 A 店權限後，舊 token 立即失效
    assert r.status_code == 401 and '重新登入' in r.get_json()['message']
    tok2 = _login(client, u['username'], u['password']).get_json()['token']
    assert client.get('/auth/me', headers=_hdr(tok2)).get_json()['store_ids'] == [sb]


def test_template_role_sync_revokes_token(client, make_user, db):
    from src.models.user import User
    u = make_user(role='operator')
    db['users'].update_one({'username': u['username']}, {'$set': {'template_id': 'T1'}})
    tok = _login(client, u['username'], u['password']).get_json()['token']
    User.update_role_by_template('T1', 'cashier')
    assert client.get('/auth/me', headers=_hdr(tok)).status_code == 401


def test_password_change_revokes_refresh_token(client, make_user, admin_headers, db):
    u = make_user(role='cashier')
    rt = _login(client, u['username'], u['password']).get_json()['refresh_token']
    uid = str(db['users'].find_one({'username': u['username']})['_id'])
    client.put(f'/user/{uid}', headers=admin_headers, json={'password': 'newpass123'})
    assert client.post('/auth/refresh', headers=_hdr(rt)).status_code == 401


def test_deleted_user_token_rejected(client, make_user, admin_headers, db):
    u = make_user(role='cashier')
    tok = _login(client, u['username'], u['password']).get_json()['token']
    uid = str(db['users'].find_one({'username': u['username']})['_id'])
    assert client.delete(f'/user/{uid}', headers=admin_headers).status_code == 200
    assert client.get('/auth/me', headers=_hdr(tok)).status_code == 401


def test_old_token_without_tv_still_valid(client, admin_headers):
    """升級前發出的 token 沒有 tv：視為版本 0，不會把所有人登出"""
    assert client.get('/auth/me', headers=admin_headers).status_code == 200


def test_account_lockout_after_repeated_failures(client, make_user, db):
    from app.auth.view import LOCK_THRESHOLD
    u = make_user(role='cashier')
    for _ in range(LOCK_THRESHOLD):
        assert _login(client, u['username'], 'wrong').status_code == 401
    r = _login(client, u['username'], u['password'])          # 鎖定期間，正確密碼也擋
    assert r.status_code == 429 and '鎖定' in r.get_json()['message']
    assert db['logs'].find_one({'action': '登入鎖定', 'username': u['username']})


def test_success_resets_failure_count(client, make_user):
    from app.auth.view import LOCK_THRESHOLD
    u = make_user(role='cashier')
    for _ in range(LOCK_THRESHOLD - 1):
        _login(client, u['username'], 'wrong')
    assert _login(client, u['username'], u['password']).status_code == 200
    for _ in range(LOCK_THRESHOLD - 1):
        _login(client, u['username'], 'wrong')
    assert _login(client, u['username'], u['password']).status_code == 200


def test_backend_password_min_length(client, admin_headers, db):
    from src.models.user_template import UserTemplate
    tid = UserTemplate.create(name='收銀', role='cashier') if hasattr(UserTemplate, 'create') else None
    r = client.post('/user/', headers=admin_headers, json={'username': 'short', 'password': '123', 'template_id': tid})
    assert r.status_code == 400 and '6' in r.get_json()['message']
    u = db['users'].insert_one({'username': 'x1', 'password': 'h', 'role': 'cashier', 'store_ids': []}).inserted_id
    assert client.put(f'/user/{u}', headers=admin_headers, json={'password': '12'}).status_code == 400
    assert client.put('/user/not-an-id', headers=admin_headers, json={'password': '123456'}).status_code == 400


def test_webhook_verifier_shared():
    import hashlib, hmac
    from app.delivery.adapters.ubereats import UberEatsClient
    from app.delivery.adapters.foodpanda import FoodpandaClient
    for cls in (UberEatsClient, FoodpandaClient):
        c = cls.__new__(cls)
        c.webhook_secret = 's3'
        sig = hmac.new(b's3', b'{}', hashlib.sha256).hexdigest()
        assert c.verify_webhook(b'{}', sig) and not c.verify_webhook(b'{}', 'bad')
        c.webhook_secret = ''
        assert not c.verify_webhook(b'{}', sig)
