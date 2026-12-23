"""
Model 輸出 JSON 的共用序列化。

原本各 model 各寫一份 _fmt：ObjectId 轉字串、時間轉 ISO，有的加 'Z'、有的沒加
（customer_order、log、store、store_role、user_template 沒加，前端只能用 parseServerDate 補救）。
資料庫一律存 UTC（不帶時區），輸出時一律加 'Z'，瀏覽器才不會當成當地時間。
"""
from datetime import datetime, timezone

from bson import ObjectId
from bson.errors import InvalidId


def parse_oid(value):
    """字串 → ObjectId；格式不對回 None（只攔格式錯誤，不吞其他例外）"""
    if isinstance(value, ObjectId):
        return value
    try:
        return ObjectId(str(value))
    except (InvalidId, TypeError):
        return None


def iso_utc(v):
    """datetime → 'YYYY-MM-DDTHH:MM:SS[.ffffff]Z'（UTC）；其他值原樣回傳"""
    if not isinstance(v, datetime):
        return v
    if v.tzinfo is not None:
        v = v.astimezone(timezone.utc).replace(tzinfo=None)
    return v.isoformat() + 'Z'


def parse_iso(s: str) -> datetime:
    """讀回 iso_utc 的輸出（含 'Z' 或 +00:00）→ 不帶時區的 UTC datetime（與資料庫格式一致）"""
    d = datetime.fromisoformat(str(s).strip().replace('Z', '+00:00'))
    if d.tzinfo is not None:
        d = d.astimezone(timezone.utc).replace(tzinfo=None)
    return d


def to_json(doc: dict, oid_keys=(), drop=()) -> dict | None:
    """
    通用輸出：_id 與 oid_keys 轉字串（None／空值保留），頂層所有 datetime 轉 iso_utc，drop 的欄位移除。
    巢狀結構不處理（各 model 自行處理，例如 status_log）。
    """
    if doc is None:
        return None
    out = {}
    for k, v in doc.items():
        if k in drop:
            continue
        if k == '_id':
            out['_id'] = str(v)
        elif k in oid_keys and v:
            out[k] = str(v) if not isinstance(v, list) else [str(x) for x in v]
        elif isinstance(v, datetime):
            out[k] = iso_utc(v)
        elif isinstance(v, ObjectId):
            out[k] = str(v)
        else:
            out[k] = v
    return out
