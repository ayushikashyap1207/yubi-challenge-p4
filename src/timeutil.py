"""Timezone and timeline helpers."""

from __future__ import annotations

from datetime import timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# IST has no DST. Using a fixed offset avoids depending on the system tz database
# inside a slim container.
IST = timezone(timedelta(hours=5, minutes=30), name="IST")


def get_timezone(name: str) -> tzinfo:
    if name in {"Asia/Kolkata", "Asia/Calcutta", "IST"}:
        return IST
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        return IST
