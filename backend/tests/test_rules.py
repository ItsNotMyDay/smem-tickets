from datetime import datetime, timezone

from app.services import (
    ALLOWED_TRANSITIONS,
    WORK_TZ,
    add_business_minutes,
    business_minutes_between,
)


def at_local(year, month, day, hour, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=WORK_TZ).astimezone(timezone.utc)


def test_add_minutes_rolls_to_next_workday():
    start = at_local(2026, 12, 21, 17)
    assert add_business_minutes(start, 120) == at_local(2026, 12, 22, 10)


def test_add_minutes_preserves_seconds_when_crossing_workday_end():
    start = datetime(2026, 12, 21, 17, 17, 20, 269000, tzinfo=WORK_TZ).astimezone(timezone.utc)
    expected = datetime(2026, 12, 22, 17, 17, 20, 269000, tzinfo=WORK_TZ).astimezone(timezone.utc)
    assert add_business_minutes(start, 540) == expected


def test_add_minutes_skips_weekend():
    start = at_local(2026, 12, 25, 17)
    assert add_business_minutes(start, 120) == at_local(2026, 12, 28, 10)


def test_start_outside_working_days_is_normalized():
    start = at_local(2026, 12, 26, 12)
    assert add_business_minutes(start, 120) == at_local(2026, 12, 28, 11)


def test_business_minutes_ignore_nights_and_weekends():
    start = at_local(2026, 12, 25, 17)
    end = at_local(2026, 12, 28, 10)
    assert business_minutes_between(start, end) == 120


def test_closed_ticket_is_terminal():
    assert ALLOWED_TRANSITIONS["CLOSED"] == set()


def test_only_documented_transitions_are_allowed():
    assert ALLOWED_TRANSITIONS["NEW"] == {"IN_PROGRESS"}
    assert ALLOWED_TRANSITIONS["IN_PROGRESS"] == {"WAITING", "RESOLVED"}
    assert ALLOWED_TRANSITIONS["WAITING"] == {"IN_PROGRESS"}
    assert ALLOWED_TRANSITIONS["RESOLVED"] == {"CLOSED", "RETURNED"}
    assert ALLOWED_TRANSITIONS["RETURNED"] == {"IN_PROGRESS"}
