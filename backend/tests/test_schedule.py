from datetime import UTC, date, datetime

import pytest

from gazzly.editions.schedule import current_slot


@pytest.mark.parametrize(
    ("now", "timezone", "day", "publish_at"),
    [
        ("2026-12-25T18:59", "UTC", "2026-12-24", "2026-12-24T20:00"),
        ("2026-12-25T19:00", "UTC", "2026-12-25", "2026-12-25T20:00"),
        ("2026-12-26T02:30", "America/Los_Angeles", "2026-12-24", "2026-12-25T04:00"),
        ("2026-12-26T03:00", "America/Los_Angeles", "2026-12-25", "2026-12-26T04:00"),
        ("2026-07-02T02:00", "America/Los_Angeles", "2026-07-01", "2026-07-02T03:00"),
        ("2026-12-25T10:30", "Asia/Tokyo", "2026-12-25", "2026-12-25T11:00"),
        ("2026-12-25T19:00", None, "2026-12-25", "2026-12-25T20:00"),
    ],
)
def test_slot_follows_local_evening(now: str, timezone: str | None, day: str, publish_at: str) -> None:
    slot = current_slot(datetime.fromisoformat(now).replace(tzinfo=UTC), timezone)
    assert slot.date == date.fromisoformat(day)
    assert slot.publish_at == datetime.fromisoformat(publish_at).replace(tzinfo=UTC)
