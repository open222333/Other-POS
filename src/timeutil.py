"""
台灣時間工具（資料庫一律存不帶時區的 UTC；營業日、報表、單號日期以台灣時間切日）。
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TZ = ZoneInfo('Asia/Taipei')
TZ_NAME = 'Asia/Taipei'


def utcnow() -> datetime:
    """現在的 UTC 時間（不帶時區，與資料庫格式一致）。取代 Python 3.12 起已棄用的 datetime.utcnow()"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def local_now() -> datetime:
    """台灣當地現在時間（帶時區）"""
    return datetime.now(TZ)


def local_today_str(fmt: str = '%Y%m%d') -> str:
    """台灣當地今天的日期字串（單號、營業日用）"""
    return local_now().strftime(fmt)


def local_to_utc(dt: datetime) -> datetime:
    """把「台灣當地、不帶時區」的 datetime 轉成不帶時區的 UTC（與 DB created_at 同格式）"""
    return dt.replace(tzinfo=TZ).astimezone(timezone.utc).replace(tzinfo=None)


def local_date_range_to_utc(date_from_str: str = '', date_to_str: str = ''):
    """
    'YYYY-MM-DD'（台灣日期）→ (UTC 起點, UTC 終點)，空字串回 None。
    格式錯誤拋 ValueError。
    """
    date_from = local_to_utc(datetime.strptime(date_from_str, '%Y-%m-%d')) if date_from_str else None
    date_to = None
    if date_to_str:
        end_local = datetime.strptime(date_to_str, '%Y-%m-%d') + timedelta(days=1) - timedelta(microseconds=1)
        date_to = local_to_utc(end_local)
    return date_from, date_to
