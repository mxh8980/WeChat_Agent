from __future__ import annotations

from datetime import datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def get_tz(tz_name: str) -> tzinfo:
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        if tz_name in {"Asia/Shanghai", "Asia/Chongqing", "PRC", "CST"}:
            return timezone(timedelta(hours=8), name="CST")
        return timezone.utc


def now_in_tz(tz_name: str) -> datetime:
    return datetime.now(get_tz(tz_name))
