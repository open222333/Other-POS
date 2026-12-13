"""[N6] 容器健康檢查 /healthz"""


def test_healthz_ok(client):
    r = client.get('/healthz')
    assert r.status_code == 200
    assert r.get_json() == {'status': 'ok', 'mongo': 'ok', 'redis': 'ok'}


def test_healthz_mongo_down_503(client, monkeypatch):
    import src.mongo as m

    class Broken:
        def command(self, *a, **k):
            raise RuntimeError('down')
    monkeypatch.setattr(m, 'get_db', lambda: Broken())
    r = client.get('/healthz')
    assert r.status_code == 503 and r.get_json()['status'] == 'down'


def test_healthz_redis_down_still_200(client, monkeypatch):
    import src.redis_client as rc

    class Broken:
        def ping(self):
            raise RuntimeError('down')
    monkeypatch.setattr(rc, 'get_redis', lambda: Broken())
    r = client.get('/healthz')
    assert r.status_code == 200 and r.get_json()['status'] == 'degraded'
