from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

BUILD_FROM = time(19)
PUBLISH_AT = time(20)
DEFAULT_TIMEZONE = "UTC"


@dataclass(frozen=True, slots=True)
class Slot:
    date: date
    publish_at: datetime


def current_slot(now: datetime, timezone: str | None) -> Slot:
    zone = ZoneInfo(timezone or DEFAULT_TIMEZONE)
    local = now.astimezone(zone)
    day = local.date() if local.time() >= BUILD_FROM else local.date() - timedelta(days=1)
    return Slot(day, datetime.combine(day, PUBLISH_AT, zone).astimezone(UTC))
