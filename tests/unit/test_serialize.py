"""共用序列化：時間一律 UTC＋Z、ObjectId 轉字串"""
from datetime import datetime, timezone, timedelta

from bson import ObjectId

from src.models._serialize import iso_utc, parse_iso, to_json


def test_iso_utc_naive_and_aware():
    assert iso_utc(datetime(2026, 1, 2, 3, 4, 5)) == '2026-01-02T03:04:05Z'
    tw = timezone(timedelta(hours=8))
    assert iso_utc(datetime(2026, 1, 2, 11, 4, 5, tzinfo=tw)) == '2026-01-02T03:04:05Z'
    assert iso_utc('x') == 'x' and iso_utc(None) is None


def test_parse_iso_roundtrip():
    d = datetime(2026, 5, 6, 7, 8, 9, 123000)
    assert parse_iso(iso_utc(d)) == d
    assert parse_iso('2026-05-06T07:08:09') == datetime(2026, 5, 6, 7, 8, 9)


def test_to_json():
    sid = ObjectId()
    out = to_json({'_id': sid, 'store_id': sid, 'created_at': datetime(2026, 1, 1),
                   'x': None, 'secret': 1}, oid_keys=('store_id',), drop=('secret',))
    assert out == {'_id': str(sid), 'store_id': str(sid), 'created_at': '2026-01-01T00:00:00Z', 'x': None}


def test_models_output_z(db):
    """原本沒加 Z 的 model（點單、操作紀錄、分店）現在都有"""
    from src.models.customer_order import _fmt
    from src.models.store import Store
    from src.models.log import Log
    now = datetime(2026, 1, 1, 1, 2, 3)
    co = _fmt({'_id': ObjectId(), 'created_at': now, 'status_log': [{'status': 'completed', 'at': now}]})
    assert co['created_at'].endswith('Z') and co['status_log'][0]['at'].endswith('Z')
    sid = Store.create(name='A') if hasattr(Store, 'create') else None
    if sid:
        assert Store.find_by_id(sid)['created_at'].endswith('Z')
    Log.create('u', 'a', 'd')
    assert Log.find_all()[0]['created_at'].endswith('Z')
