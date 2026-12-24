from datetime import datetime, timezone
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import Session as DBSession

from app.database import Base
from app.models import Category, KnowledgeEntry, User
from app.services import (
    ALLOWED_TRANSITIONS,
    WORK_TZ,
    add_business_minutes,
    business_minutes_between,
    parse_triage_output,
    parse_triage_output_detailed,
    sanitize_llm_debug_content,
    search_knowledge_base,
    notify_ticket_message_participant,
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


def test_triage_parser_rejects_missing_category_or_unknown_priority():
    assert parse_triage_output(
        '{"priority":"P3","specialist_required":true,"answer":"","questions":[]}'
    ) is None
    assert parse_triage_output(
        '{"category_code":"SOFTWARE","priority":"P9",'
        '"specialist_required":true,"answer":"","questions":[]}'
    ) is None


def test_knowledge_tool_searches_published_articles_across_categories():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with DBSession(engine) as db:
            category = Category(code="ACCOUNT", name="Учетные записи")
            author = User(
                name="Тестовый автор",
                email="knowledge-test@example.local",
                password_hash="not-used",
                department="ИТ",
            )
            db.add_all([category, author])
            db.flush()
            published = KnowledgeEntry(
                title="Сброс пароля Windows",
                category_id=category.id,
                problem="Не удается войти в учетную запись после смены пароля",
                resolution="Проверьте раскладку и обновите сохраненные учетные данные.",
                keywords="пароль Windows вход учетная запись",
                status="PUBLISHED",
                created_by=author.id,
            )
            draft = KnowledgeEntry(
                title="Черновик сброса пароля",
                category_id=category.id,
                problem="Не удается войти в учетную запись после смены пароля",
                resolution="Черновое решение.",
                keywords="пароль Windows вход",
                status="DRAFT",
                created_by=author.id,
            )
            db.add_all([published, draft])
            db.commit()

            results = search_knowledge_base(db, "Не могу сбросить пароль Windows")
            assert [item["id"] for item in results] == [published.id]
            assert results[0]["category_code"] == "ACCOUNT"
            assert results[0]["resolution"].startswith("Проверьте")
    finally:
        engine.dispose()



def test_triage_parser_extracts_json_from_model_prose_and_code_fence():
    content = """Готово:
```json
{"category_code":"SOFTWARE","priority":"P3","specialist_required":false,
 "specialist_reason":"","answer":"Перезапустите приложение","questions":[],"knowledge_entry_ids":[]}
```
"""
    result, error = parse_triage_output_detailed(content)
    assert error is None
    assert result is not None
    assert result["category_code"] == "SOFTWARE"
    assert result["answer"] == "Перезапустите приложение"


def test_triage_parser_explains_missing_required_fields():
    result, error = parse_triage_output_detailed(
        '{"category_code":"NETWORK","specialist_required":true}'
    )
    assert result is None
    assert error == "Некорректный или отсутствующий priority; ожидается P1, P2, P3 или P4"


def test_triage_parser_reports_non_json_generation():
    result, error = parse_triage_output_detailed("Готово, проверьте настройки сети.")
    assert result is None
    assert error == "В ответе не найден JSON-объект"


def test_debug_diagnostics_hide_explicit_think_blocks():
    content = '<think>private reasoning</think>{"priority":"P3"}'
    sanitized = sanitize_llm_debug_content(content)
    assert "private reasoning" not in sanitized
    assert "скрытый блок рассуждений пропущен" in sanitized
    assert '{"priority":"P3"}' in sanitized


def test_triage_parser_ignores_json_inside_explicit_think_block():
    content = (
        '<think>{"category_code":"OTHER","priority":"P1"}</think>'
        '{"category_code":"SOFTWARE","priority":"P3","specialist_required":false,'
        '"answer":"Ответ","questions":[],"knowledge_entry_ids":[]}'
    )
    visible_output = sanitize_llm_debug_content(content, limit=30000)
    result, error = parse_triage_output_detailed(visible_output)
    assert error is None
    assert result is not None
    assert result["category_code"] == "SOFTWARE"
    assert result["priority"] == "P3"



def test_ticket_message_api_route_is_registered():
    from app.main import app

    message_routes = [
        route for route in app.routes
        if getattr(route, "path", "") == "/api/tickets/{ticket_id}/messages"
    ]
    assert len(message_routes) == 1
    assert "POST" in message_routes[0].methods



def test_new_message_notifies_the_other_ticket_participant():
    class RecordingDB:
        def __init__(self):
            self.items = []

        def add(self, item):
            self.items.append(item)

    ticket = SimpleNamespace(
        id="ticket-1",
        number="ST-TEST-1",
        requester_id="requester-1",
        assignee_id="specialist-1",
    )
    db = RecordingDB()

    assert notify_ticket_message_participant(db, ticket, "requester-1", "USER") is True
    assert len(db.items) == 1
    assert db.items[0].user_id == "specialist-1"
    assert db.items[0].ticket_id == "ticket-1"
    assert db.items[0].title == "Новое сообщение от заявителя"

    assert notify_ticket_message_participant(db, ticket, "specialist-1", "IT_SPECIALIST") is True
    assert len(db.items) == 2
    assert db.items[1].user_id == "requester-1"
    assert db.items[1].title == "Новое сообщение от специалиста"


def test_ticket_message_sender_does_not_notify_themselves():
    class RecordingDB:
        def __init__(self):
            self.items = []

        def add(self, item):
            self.items.append(item)

    ticket = SimpleNamespace(
        id="ticket-2",
        number="ST-TEST-2",
        requester_id="requester-2",
        assignee_id="requester-2",
    )
    db = RecordingDB()
    assert notify_ticket_message_participant(db, ticket, "requester-2", "USER") is False
    assert db.items == []
