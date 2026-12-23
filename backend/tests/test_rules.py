from datetime import datetime, timezone

from app.services import (
    ALLOWED_TRANSITIONS,
    WORK_TZ,
    add_business_minutes,
    business_minutes_between,
    parse_triage_output,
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


def test_triage_parser_accepts_model_selected_category_priority_and_handoff():
    result = parse_triage_output(
        '{"category_code":"NETWORK","priority":"P2","specialist_required":true,'
        '"specialist_reason":"Массовый сбой","answer":"","questions":[],"knowledge_entry_ids":[]}'
    )
    assert result is not None
    assert result["category_code"] == "NETWORK"
    assert result["priority"] == "P2"
    assert result["specialist_required"] is True


def test_triage_parser_allows_general_answer_without_knowledge_article():
    fence = chr(96) * 3
    content = (
        fence + "json\n"
        '{"category_code":"SOFTWARE","priority":"P3",'
        '"specialist_required":false,"specialist_reason":"",'
        '"answer":"Перезапустите приложение и проверьте обновления.",'
        '"questions":[],"knowledge_entry_ids":[]}\n'
        + fence
    )
    result = parse_triage_output(content)
    assert result is not None
    assert result["specialist_required"] is False
    assert result["answer"].startswith("Перезапустите")


def test_triage_parser_fails_safe_when_specialist_decision_is_missing():
    result = parse_triage_output(
        '{"category_code":"OTHER","priority":"P4","answer":"Ответ",'
        '"questions":[],"knowledge_entry_ids":[]}'
    )
    assert result is not None
    assert result["specialist_required"] is True


def test_triage_parser_rejects_non_json_output():
    assert parse_triage_output("Модель не вернула структурированный ответ") is None
