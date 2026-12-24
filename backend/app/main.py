import asyncio
import csv
import hashlib
import io
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import (
    BackgroundTasks, Depends, FastAPI, File, Form, Header, HTTPException,
    UploadFile, status
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload

from .database import Base, SessionLocal, engine, get_db
from .models import (
    Attachment, AuditLog, Category, Competency, ConfigEntry, ClarifyingQuestion,
    KnowledgeEntry, KnowledgeStep, Message, Notification, Role, SLA, Ticket,
    User, WaitingPeriod, utcnow
)
from .security import create_access_token, get_current_user, hash_password, require_roles, user_payload, verify_password
from .services import (
    ALLOWED_TRANSITIONS, PRIORITY_LABELS, ROLE_LABELS, STATUS_LABELS,
    add_business_minutes, add_message, audit, business_minutes_between,
    call_local_llm, choose_assignee, config_values, notify, process_ticket,
    run_scheduler, sla_minutes
)

APP_NAME = "SMEM Tickets"
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", "./uploads")).resolve()
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_FILES = 5

app = FastAPI(
    title="SMEM Tickets API",
    description="Система учета заявок и интеллектуальной поддержки сотрудников",
    version="1.0.0",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)
origins = [item.strip() for item in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://localhost:8080").split(",") if item.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class LoginBody(BaseModel):
    email: str
    password: str


class StatusBody(BaseModel):
    status: str
    reason: str | None = None
    resume_at: datetime | None = None
    resolution: str | None = None
    minutes_spent: int | None = Field(default=None, ge=0)


class MessageBody(BaseModel):
    content: str = Field(min_length=1, max_length=10000)


class FeedbackBody(BaseModel):
    decision: str
    comment: str | None = None


class KnowledgeBody(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    category_id: str
    problem: str = Field(min_length=3)
    resolution: str = Field(min_length=3)
    keywords: str = ""
    steps: list[str] = Field(default_factory=list)
    status: str = "DRAFT"


class UserCreateBody(BaseModel):
    name: str
    email: str
    password: str = Field(min_length=10)
    department: str | None = None
    roles: list[str] = ["employee"]


class UserUpdateBody(BaseModel):
    name: str | None = None
    department: str | None = None
    is_active: bool | None = None
    roles: list[str] | None = None


class LLMConfigBody(BaseModel):
    base_url: str = ""
    model: str = ""
    api_key: str = ""
    timeout: int = Field(default=120, ge=1, le=180)
    enabled: bool = False


class SLABody(BaseModel):
    response_minutes: int = Field(ge=1)
    resolution_minutes: int = Field(ge=1)


class CategoryBody(BaseModel):
    code: str
    name: str


class CompetencyBody(BaseModel):
    user_id: str
    category_id: str
    score: float = Field(ge=0, le=10)


def role_codes(user: User) -> set[str]:
    return {role.code for role in user.roles}


def is_manager(user: User) -> bool:
    return bool(role_codes(user).intersection({"coordinator", "admin"}))


def can_access_ticket(user: User, ticket: Ticket) -> bool:
    roles = role_codes(user)
    if is_manager(user) or ticket.requester_id == user.id or ticket.assignee_id == user.id:
        return True
    return "specialist" in roles and ticket.assignee_id is None


def require_ticket(db: Session, ticket_id: str, user: User) -> Ticket:
    ticket = db.query(Ticket).options(
        selectinload(Ticket.messages).selectinload(Message.author),
        selectinload(Ticket.attachments),
        selectinload(Ticket.questions),
        selectinload(Ticket.waiting_periods),
    ).filter(Ticket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(404, "Заявка не найдена")
    if not can_access_ticket(user, ticket):
        raise HTTPException(403, "Нет доступа к этой заявке")
    return ticket


def ticket_payload(ticket: Ticket) -> dict:
    return {
        "id": ticket.id,
        "number": ticket.number,
        "subject": ticket.subject,
        "description": ticket.description,
        "category": {"id": ticket.category.id, "code": ticket.category.code, "name": ticket.category.name},
        "priority": ticket.priority,
        "priority_label": PRIORITY_LABELS.get(ticket.priority, ticket.priority),
        "status": ticket.status,
        "status_label": STATUS_LABELS.get(ticket.status, ticket.status),
        "requester": {"id": ticket.requester.id, "name": ticket.requester.name, "email": ticket.requester.email},
        "assignee": ({"id": ticket.assignee.id, "name": ticket.assignee.name, "email": ticket.assignee.email} if ticket.assignee else None),
        "created_at": ticket.created_at.isoformat(),
        "updated_at": ticket.updated_at.isoformat(),
        "requested_deadline": ticket.requested_deadline.isoformat() if ticket.requested_deadline else None,
        "first_response_deadline": ticket.first_response_deadline.isoformat() if ticket.first_response_deadline else None,
        "resolution_deadline": ticket.resolution_deadline.isoformat() if ticket.resolution_deadline else None,
        "accepted_at": ticket.accepted_at.isoformat() if ticket.accepted_at else None,
        "resolved_at": ticket.resolved_at.isoformat() if ticket.resolved_at else None,
        "closed_at": ticket.closed_at.isoformat() if ticket.closed_at else None,
        "resolution": ticket.resolution,
        "resolution_minutes": ticket.resolution_minutes,
        "returned_count": ticket.returned_count,
        "is_incomplete": ticket.is_incomplete,
        "llm_unavailable": ticket.llm_unavailable,
        "waiting_reason": ticket.waiting_reason,
        "waiting_until": ticket.waiting_until.isoformat() if ticket.waiting_until else None,
        "previous_request_id": ticket.previous_request_id,
        "version": ticket.version,
        "messages": [
            {
                "id": m.id, "author_type": m.author_type,
                "author": m.author.name if m.author else ("AI-ассистент" if m.author_type == "LLM" else "Система"),
                "content": m.content, "created_at": m.created_at.isoformat(),
            } for m in ticket.messages
        ],
        "attachments": [
            {"id": a.id, "name": a.original_name, "size": a.size, "content_type": a.content_type,
             "url": "/api/attachments/" + a.id}
            for a in ticket.attachments
        ],
        "questions": [
            {"id": q.id, "position": q.position, "question": q.question, "answer": q.answer}
            for q in ticket.questions
        ],
        "history": [
            {"id": p.id, "reason": p.reason, "started_at": p.started_at.isoformat(),
             "ended_at": p.ended_at.isoformat() if p.ended_at else None,
             "planned_resume_at": p.planned_resume_at.isoformat() if p.planned_resume_at else None}
            for p in ticket.waiting_periods
        ],
    }


def list_ticket_query(db: Session, user: User):
    query = db.query(Ticket).options(
        selectinload(Ticket.category), selectinload(Ticket.requester), selectinload(Ticket.assignee)
    )
    if is_manager(user):
        return query
    if "specialist" in role_codes(user):
        return query.filter(or_(Ticket.assignee_id == user.id, Ticket.assignee_id.is_(None)))
    return query.filter(Ticket.requester_id == user.id)


def ticket_summary(ticket: Ticket) -> dict:
    return {
        "id": ticket.id, "number": ticket.number, "subject": ticket.subject,
        "category": ticket.category.name, "priority": ticket.priority,
        "priority_label": PRIORITY_LABELS.get(ticket.priority, ticket.priority),
        "status": ticket.status, "status_label": STATUS_LABELS.get(ticket.status, ticket.status),
        "requester": ticket.requester.name,
        "assignee": ticket.assignee.name if ticket.assignee else "Не назначен",
        "created_at": ticket.created_at.isoformat(),
        "resolution_deadline": ticket.resolution_deadline.isoformat() if ticket.resolution_deadline else None,
        "requested_deadline": ticket.requested_deadline.isoformat() if ticket.requested_deadline else None,
        "llm_unavailable": ticket.llm_unavailable,
    }


def init_database() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        for code, name in ROLE_LABELS.items():
            if not db.query(Role).filter(Role.code == code).first():
                db.add(Role(code=code, name=name))
        db.flush()
        categories = [
            ("HARDWARE", "Оборудование"), ("SOFTWARE", "Программное обеспечение"),
            ("NETWORK", "Сеть и доступ"), ("ACCOUNT", "Учетные записи"),
            ("LOCATION", "Рабочее место"), ("OTHER", "Другое"),
        ]
        for code, name in categories:
            if not db.query(Category).filter(Category.code == code).first():
                db.add(Category(code=code, name=name))
        defaults = {
            "P1": (120, 240), "P2": (240, 540),
            "P3": (540, 1620), "P4": (1620, 2700),
        }
        for priority, (response, resolution) in defaults.items():
            rule = db.query(SLA).filter(SLA.priority == priority).first()
            if not rule:
                db.add(SLA(priority=priority, response_minutes=response, resolution_minutes=resolution))
        db.flush()
        admin_email = os.getenv("ADMIN_EMAIL", "admin@local.test").lower()
        admin = db.query(User).filter(User.email == admin_email).first()
        if not admin:
            admin_role = db.query(Role).filter(Role.code == "admin").one()
            admin = User(
                name=os.getenv("ADMIN_NAME", "Системный администратор"),
                email=admin_email,
                password_hash=hash_password(os.getenv("ADMIN_PASSWORD", "ChangeMeNow!")),
                department="ИТ",
                roles=[admin_role],
            )
            db.add(admin)
        if os.getenv("SEED_DEMO_USERS", "true").lower() == "true":
            demo_accounts = [
                ("employee@local.test", "Демонстрационный сотрудник", "Employee123!", "employee"),
                ("specialist@local.test", "Демонстрационный специалист", "Specialist123!", "specialist"),
                ("coordinator@local.test", "Руководитель ИТ-отдела", "Coordinator123!", "coordinator"),
            ]
            for email, name, password, role_code in demo_accounts:
                if not db.query(User).filter(User.email == email).first():
                    role = db.query(Role).filter(Role.code == role_code).one()
                    person = User(name=name, email=email, password_hash=hash_password(password), department="ИТ", roles=[role])
                    db.add(person)
        db.commit()
    finally:
        db.close()


async def scheduler_loop() -> None:
    while True:
        await asyncio.sleep(60)
        try:
            await asyncio.to_thread(run_scheduler)
        except Exception:
            # One failed scheduler iteration must not stop API serving.
            continue


@app.on_event("startup")
async def on_startup() -> None:
    init_database()
    app.state.scheduler_task = asyncio.create_task(scheduler_loop())


@app.on_event("shutdown")
async def on_shutdown() -> None:
    task = getattr(app.state, "scheduler_task", None)
    if task:
        task.cancel()


@app.get("/api/health")
def health():
    return {"status": "ok", "service": APP_NAME, "version": app.version}


@app.post("/api/auth/login")
def login(body: LoginBody, db: Session = Depends(get_db)):
    user = db.query(User).options(selectinload(User.roles)).filter(User.email == body.email.lower()).first()
    if not user or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Неверный логин или пароль")
    return {"access_token": create_access_token(user.id), "token_type": "bearer", "user": user_payload(user)}


@app.get("/api/auth/me")
def me(user: User = Depends(get_current_user)):
    return user_payload(user)


@app.get("/api/catalog/categories")
def categories(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return [{"id": c.id, "code": c.code, "name": c.name} for c in db.query(Category).filter(Category.is_active.is_(True)).order_by(Category.name).all()]


@app.get("/api/tickets")
def list_tickets(
    status_filter: str | None = None,
    priority: str | None = None,
    q: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    query = list_ticket_query(db, user)
    if status_filter:
        query = query.filter(Ticket.status == status_filter)
    if priority:
        query = query.filter(Ticket.priority == priority)
    if q:
        pattern = "%" + q.strip() + "%"
        query = query.filter(or_(Ticket.number.ilike(pattern), Ticket.subject.ilike(pattern), Ticket.description.ilike(pattern)))
    tickets = query.order_by(Ticket.created_at.desc()).limit(500).all()
    return [ticket_summary(t) for t in tickets]


@app.post("/api/tickets", status_code=201)
async def create_ticket(
    background_tasks: BackgroundTasks,
    subject: str = Form(...),
    description: str = Form(...),
    files: list[UploadFile] = File(default=[]),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    subject, description = subject.strip(), description.strip()
    if not subject or len(subject) > 200 or not description:
        raise HTTPException(422, "Укажите тему (до 200 символов) и описание проблемы")
    if len(files) > MAX_FILES:
        raise HTTPException(413, "Можно прикрепить не более пяти файлов")
    if idempotency_key:
        existing = db.query(Ticket).filter(Ticket.idempotency_key == idempotency_key).first()
        if existing:
            if existing.requester_id != user.id:
                raise HTTPException(409, "Ключ идемпотентности уже использован")
            return ticket_summary(existing)

    # These are temporary defaults only. AI triage replaces category and priority
    # and calculates final SLA deadlines before answering or routing the ticket.
    default_category = db.query(Category).filter(
        Category.code == "OTHER",
        Category.is_active.is_(True),
    ).first()
    if not default_category:
        default_category = db.query(Category).filter(
            Category.is_active.is_(True)
        ).order_by(Category.code).first()
    if not default_category:
        raise HTTPException(503, "Нет активных категорий для регистрации заявки")

    now = utcnow()
    response_minutes, resolution_minutes = sla_minutes(db, "P3")
    ticket_id = str(uuid4())
    ticket = Ticket(
        id=ticket_id,
        number="ST-%s-%s" % (now.strftime("%y%m%d"), uuid4().hex[:6].upper()),
        subject=subject,
        description=description,
        category_id=default_category.id,
        priority="P3",
        status="NEW",
        requester_id=user.id,
        requested_deadline=None,
        first_response_deadline=add_business_minutes(now, response_minutes),
        resolution_deadline=add_business_minutes(now, resolution_minutes),
        idempotency_key=idempotency_key[:128] if idempotency_key else None,
    )
    db.add(ticket)
    db.flush()
    add_message(
        db, ticket,
        "Заявка зарегистрирована. AI определяет категорию, приоритет и сроки, затем проверит базу знаний.",
        user.id, "SYSTEM"
    )
    saved_paths = []
    try:
        for upload in files:
            if not upload.filename:
                continue
            data = await upload.read()
            if len(data) > MAX_FILE_BYTES:
                raise HTTPException(413, "Файл %s превышает 10 Мбайт" % upload.filename)
            stored = uuid4().hex + Path(upload.filename).suffix[:12]
            target = UPLOAD_DIR / stored
            target.write_bytes(data)
            saved_paths.append(target)
            safe_name = Path(upload.filename).name[:255]
            db.add(Attachment(
                ticket_id=ticket.id, original_name=safe_name, stored_name=stored,
                content_type=upload.content_type or "application/octet-stream",
                size=len(data), sha256=hashlib.sha256(data).hexdigest(),
            ))
        audit(db, "TICKET_CREATED", user.id, ticket.id, {"triage": "pending"})
        db.commit()
    except Exception:
        db.rollback()
        for path in saved_paths:
            path.unlink(missing_ok=True)
        raise
    background_tasks.add_task(process_ticket, ticket.id)
    db.refresh(ticket)
    return ticket_summary(ticket)



@app.get("/api/tickets/{ticket_id}")
def get_ticket(ticket_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return ticket_payload(require_ticket(db, ticket_id, user))


@app.patch("/api/tickets/{ticket_id}/status")
def change_ticket_status(
    ticket_id: str,
    body: StatusBody,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    ticket = require_ticket(db, ticket_id, user)
    target = body.status
    if target not in ALLOWED_TRANSITIONS.get(ticket.status, set()):
        raise HTTPException(409, "Недопустимый переход статуса: %s → %s" % (STATUS_LABELS.get(ticket.status, ticket.status), STATUS_LABELS.get(target, target)))
    roles = role_codes(user)
    can_operate = (
        is_manager(user)
        or ticket.assignee_id == user.id
        or ("specialist" in roles and ticket.assignee_id is None)
    )
    if target in {"IN_PROGRESS", "WAITING", "RESOLVED"} and not can_operate:
        raise HTTPException(403, "Изменять статус может назначенный специалист")
    if target == "IN_PROGRESS" and ticket.assignee_id not in {None, user.id} and not is_manager(user):
        raise HTTPException(403, "Заявка уже назначена другому специалисту")
    now = utcnow()
    if target == "IN_PROGRESS":
        if ticket.assignee_id is None:
            ticket.assignee_id = user.id
        if ticket.status == "NEW" and ticket.accepted_at is None:
            ticket.accepted_at = now
        for period in ticket.waiting_periods:
            if period.ended_at is None:
                period.ended_at = now
                paused_minutes = business_minutes_between(period.started_at, now)
                if ticket.resolution_deadline and paused_minutes:
                    ticket.resolution_deadline = add_business_minutes(ticket.resolution_deadline, paused_minutes)
        ticket.waiting_reason, ticket.waiting_until = None, None
    elif target == "WAITING":
        if not body.reason or not body.reason.strip():
            raise HTTPException(422, "Укажите причину ожидания")
        ticket.waiting_reason = body.reason.strip()[:500]
        ticket.waiting_until = body.resume_at
        db.add(WaitingPeriod(ticket_id=ticket.id, reason=ticket.waiting_reason, planned_resume_at=body.resume_at))
    elif target == "RESOLVED":
        if not body.resolution or len(body.resolution.strip()) < 3:
            raise HTTPException(422, "Перед закрытием работы зафиксируйте решение")
        ticket.resolution = body.resolution.strip()
        ticket.resolved_at = now
        elapsed = business_minutes_between(ticket.created_at, now)
        waiting = 0
        for period in ticket.waiting_periods:
            end = period.ended_at or now
            waiting += business_minutes_between(period.started_at, end)
        ticket.resolution_minutes = max(0, elapsed - waiting)
        add_message(db, ticket, "Решение специалиста:\\n\\n" + ticket.resolution, user.id, "IT_SPECIALIST")
        notify(db, ticket.requester_id, "Заявка решена", "Специалист отметил заявку %s как решенную. Подтвердите результат или верните заявку." % ticket.number, ticket.id)
    ticket.status = target
    ticket.version += 1
    audit(db, "STATUS_CHANGED", user.id, ticket.id, {"status": target})
    if target == "IN_PROGRESS":
        notify(db, ticket.requester_id, "Заявка принята", "Заявка %s взята в работу или возобновлена." % ticket.number, ticket.id)
    elif target == "WAITING":
        notify(db, ticket.requester_id, "Заявка ожидает", "По заявке %s требуется ожидание: %s." % (ticket.number, ticket.waiting_reason), ticket.id)
    db.commit()
    db.refresh(ticket)
    return ticket_payload(require_ticket(db, ticket.id, user))


@app.post("/api/tickets/{ticket_id}/feedback")
def ticket_feedback(ticket_id: str, body: FeedbackBody, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    ticket = require_ticket(db, ticket_id, user)
    if ticket.requester_id != user.id:
        raise HTTPException(403, "Подтвердить решение может только заявитель")
    if ticket.status != "RESOLVED":
        raise HTTPException(409, "Обратная связь доступна только для решенной заявки")
    now = utcnow()
    if body.decision == "confirm":
        if not ticket.resolution:
            raise HTTPException(409, "Нельзя закрыть заявку без описания решения")
        ticket.status, ticket.closed_at = "CLOSED", now
        add_message(db, ticket, "Заявитель подтвердил решение." + (("\\n" + body.comment) if body.comment else ""), user.id, "USER")
        notify(db, ticket.assignee_id, "Решение подтверждено", "Заявка %s закрыта заявителем." % ticket.number, ticket.id)
    elif body.decision == "return":
        ticket.status = "RETURNED"
        ticket.returned_count += 1
        ticket.resolved_at = None
        add_message(db, ticket, "Заявитель вернул заявку на доработку." + (("\\n" + body.comment) if body.comment else ""), user.id, "USER")
        notify(db, ticket.assignee_id, "Заявка возвращена", "Заявка %s требует доработки." % ticket.number, ticket.id)
        if ticket.returned_count >= 2:
            coordinators = [u for u in db.query(User).all() if role_codes(u).intersection({"coordinator", "admin"})]
            for coordinator in coordinators:
                notify(db, coordinator.id, "Эскалация возврата", "Заявка %s возвращена повторно и требует внимания руководителя." % ticket.number, ticket.id)
    else:
        raise HTTPException(422, "Ожидается confirm или return")
    ticket.version += 1
    audit(db, "USER_FEEDBACK", user.id, ticket.id, {"decision": body.decision, "returned_count": ticket.returned_count})
    db.commit()
    return ticket_payload(require_ticket(db, ticket.id, user))


@app.post("/api/tickets/{ticket_id}/messages")
def add_ticket_message(
    ticket_id: str,
    body: MessageBody,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    ticket = require_ticket(db, ticket_id, user)
    if ticket.status == "CLOSED":
        raise HTTPException(409, "Нельзя добавлять сообщения в закрытую заявку")
    author_type = "IT_SPECIALIST" if "specialist" in role_codes(user) or is_manager(user) else "USER"
    content = body.content.strip()
    if not content:
        raise HTTPException(422, "Сообщение не может быть пустым")
    add_message(db, ticket, content, user.id, author_type)

    recipient_notified = False
    if ticket.status == "WAITING" and ticket.requester_id == user.id:
        was_ai_clarification = ticket.waiting_reason == "Ожидается уточнение от заявителя"
        if was_ai_clarification:
            for question in ticket.questions:
                if question.answer is None:
                    question.answer = content
                    question.answered_at = utcnow()
        now = utcnow()
        for period in ticket.waiting_periods:
            if period.ended_at is None:
                period.ended_at = now
                paused_minutes = business_minutes_between(period.started_at, now)
                if ticket.resolution_deadline and paused_minutes:
                    ticket.resolution_deadline = add_business_minutes(ticket.resolution_deadline, paused_minutes)
        ticket.status, ticket.is_incomplete = "IN_PROGRESS", False
        ticket.waiting_reason, ticket.waiting_until = None, None
        if was_ai_clarification:
            background_tasks.add_task(process_ticket, ticket.id)
        elif ticket.assignee_id:
            notify(
                db, ticket.assignee_id, "Новое сообщение от заявителя",
                "По заявке %s поступила дополнительная информация; работа возобновлена." % ticket.number,
                ticket.id,
            )
            recipient_notified = True
        else:
            assignee = choose_assignee(db, ticket.category_id)
            ticket.assignee_id = assignee.id if assignee else None
            if ticket.assignee_id:
                notify(
                    db, ticket.assignee_id, "Новое сообщение от заявителя",
                    "Заявка %s возобновлена и требует продолжения работы." % ticket.number,
                    ticket.id,
                )
                recipient_notified = True

    if not recipient_notified:
        if author_type == "USER":
            if ticket.assignee_id and ticket.assignee_id != user.id:
                notify(
                    db, ticket.assignee_id, "Новое сообщение от заявителя",
                    "По заявке %s появилось новое сообщение." % ticket.number,
                    ticket.id,
                )
        elif ticket.requester_id != user.id:
            notify(
                db, ticket.requester_id, "Новое сообщение от специалиста",
                "По вашей заявке %s появилось новое сообщение от специалиста." % ticket.number,
                ticket.id,
            )

    ticket.version += 1
    audit(db, "MESSAGE_ADDED", user.id, ticket.id, {"author_type": author_type})
    db.commit()
    return ticket_payload(require_ticket(db, ticket.id, user))


@app.get("/api/attachments/{attachment_id}")
def download_attachment(attachment_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    attachment = db.query(Attachment).filter(Attachment.id == attachment_id).first()
    if not attachment:
        raise HTTPException(404, "Файл не найден")
    ticket = db.query(Ticket).filter(Ticket.id == attachment.ticket_id).first()
    if not ticket:
        raise HTTPException(404, "Заявка для вложения не найдена")
    if not can_access_ticket(user, ticket):
        raise HTTPException(403, "Нет доступа к файлу")
    path = UPLOAD_DIR / attachment.stored_name
    if not path.is_file():
        raise HTTPException(404, "Файл отсутствует в хранилище")
    return FileResponse(path, filename=attachment.original_name, media_type=attachment.content_type)


@app.get("/api/knowledge")
def list_knowledge(
    q: str | None = None,
    category_id: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    query = db.query(KnowledgeEntry).options(
        selectinload(KnowledgeEntry.category), selectinload(KnowledgeEntry.author),
        selectinload(KnowledgeEntry.steps),
    )
    if not role_codes(user).intersection({"specialist", "coordinator", "admin"}):
        query = query.filter(KnowledgeEntry.status == "PUBLISHED")
    if q:
        pattern = "%" + q.strip() + "%"
        query = query.filter(or_(KnowledgeEntry.title.ilike(pattern), KnowledgeEntry.problem.ilike(pattern), KnowledgeEntry.keywords.ilike(pattern)))
    if category_id:
        query = query.filter(KnowledgeEntry.category_id == category_id)
    entries = query.order_by(KnowledgeEntry.updated_at.desc()).limit(300).all()
    return [
        {
            "id": e.id, "title": e.title, "category": {"id": e.category.id, "name": e.category.name},
            "problem": e.problem, "resolution": e.resolution, "keywords": e.keywords,
            "status": e.status, "usage_count": e.usage_count, "author": e.author.name,
            "created_by": e.created_by,
            "steps": [s.content for s in e.steps], "updated_at": e.updated_at.isoformat(),
        } for e in entries
    ]


@app.post("/api/knowledge", status_code=201)
def create_knowledge(body: KnowledgeBody, db: Session = Depends(get_db), user: User = Depends(require_roles("specialist", "coordinator", "admin"))):
    if body.status not in {"DRAFT", "PUBLISHED"}:
        raise HTTPException(422, "Неизвестный статус публикации")
    if body.status == "PUBLISHED" and "admin" not in role_codes(user):
        raise HTTPException(403, "Публиковать статьи может администратор")
    entry = KnowledgeEntry(
        title=body.title, category_id=body.category_id, problem=body.problem,
        resolution=body.resolution, keywords=body.keywords, status=body.status, created_by=user.id,
    )
    db.add(entry)
    db.flush()
    for index, step in enumerate(body.steps, start=1):
        if step.strip():
            db.add(KnowledgeStep(entry_id=entry.id, position=index, content=step.strip()))
    audit(db, "KNOWLEDGE_CREATED", user.id, None, {"entry_id": entry.id, "status": entry.status})
    db.commit()
    return {"id": entry.id, "status": entry.status}


@app.put("/api/knowledge/{entry_id}")
def update_knowledge(entry_id: str, body: KnowledgeBody, db: Session = Depends(get_db), user: User = Depends(require_roles("specialist", "coordinator", "admin"))):
    entry = db.query(KnowledgeEntry).filter(KnowledgeEntry.id == entry_id).first()
    if not entry:
        raise HTTPException(404, "Статья не найдена")
    if entry.created_by != user.id and "admin" not in role_codes(user):
        raise HTTPException(403, "Редактировать чужую статью может администратор")
    if body.status == "PUBLISHED" and "admin" not in role_codes(user):
        raise HTTPException(403, "Публиковать статьи может администратор")
    entry.title, entry.category_id = body.title, body.category_id
    entry.problem, entry.resolution = body.problem, body.resolution
    entry.keywords, entry.status = body.keywords, body.status
    entry.steps.clear()
    for index, step in enumerate(body.steps, start=1):
        if step.strip():
            entry.steps.append(KnowledgeStep(position=index, content=step.strip()))
    audit(db, "KNOWLEDGE_UPDATED", user.id, None, {"entry_id": entry.id})
    db.commit()
    return {"id": entry.id, "status": entry.status}


@app.delete("/api/knowledge/{entry_id}")
def delete_knowledge(entry_id: str, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    entry = db.query(KnowledgeEntry).filter(KnowledgeEntry.id == entry_id).first()
    if not entry:
        raise HTTPException(404, "Статья не найдена")
    db.delete(entry)
    audit(db, "KNOWLEDGE_DELETED", user.id, None, {"entry_id": entry_id})
    db.commit()
    return {"ok": True}


@app.post("/api/tickets/{ticket_id}/knowledge-suggestion")
def suggest_knowledge(ticket_id: str, db: Session = Depends(get_db), user: User = Depends(require_roles("specialist", "coordinator", "admin"))):
    ticket = require_ticket(db, ticket_id, user)
    if ticket.status not in {"RESOLVED", "CLOSED"} or not ticket.resolution:
        raise HTTPException(409, "Сначала зафиксируйте решение заявки")
    entry = KnowledgeEntry(
        title=ticket.subject, category_id=ticket.category_id, problem=ticket.description,
        resolution=ticket.resolution, keywords="", status="DRAFT", created_by=user.id,
    )
    db.add(entry)
    db.commit()
    return {"id": entry.id, "status": entry.status}


@app.get("/api/notifications")
def notifications(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(Notification).filter(Notification.user_id == user.id).order_by(Notification.created_at.desc()).limit(100).all()
    return [
        {"id": n.id, "ticket_id": n.ticket_id, "title": n.title, "message": n.message,
         "is_read": n.is_read, "created_at": n.created_at.isoformat()}
        for n in rows
    ]


@app.patch("/api/notifications/{notification_id}/read")
def mark_notification_read(notification_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    item = db.query(Notification).filter(Notification.id == notification_id, Notification.user_id == user.id).first()
    if not item:
        raise HTTPException(404, "Уведомление не найдено")
    item.is_read = True
    db.commit()
    return {"ok": True}


@app.get("/api/reports/summary")
def report_summary(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    tickets = list_ticket_query(db, user).all()
    total = len(tickets)
    status_counts = {code: sum(1 for t in tickets if t.status == code) for code in STATUS_LABELS}
    priority_counts = {code: sum(1 for t in tickets if t.priority == code) for code in PRIORITY_LABELS}
    resolved = [t.resolution_minutes for t in tickets if t.resolution_minutes is not None]
    overdue = sum(
        1 for t in tickets
        if t.status not in {"RESOLVED", "CLOSED"} and t.resolution_deadline and
        t.resolution_deadline.replace(tzinfo=timezone.utc) < utcnow()
    )
    by_category = {}
    for ticket in tickets:
        by_category[ticket.category.name] = by_category.get(ticket.category.name, 0) + 1
    by_assignee = {}
    for ticket in tickets:
        name = ticket.assignee.name if ticket.assignee else "Не назначен"
        by_assignee[name] = by_assignee.get(name, 0) + 1
    return {
        "total": total, "statuses": status_counts, "priorities": priority_counts,
        "average_resolution_minutes": round(sum(resolved) / len(resolved)) if resolved else None,
        "overdue": overdue, "by_category": by_category, "by_assignee": by_assignee,
    }


@app.get("/api/reports/export.csv")
def export_report(db: Session = Depends(get_db), user: User = Depends(require_roles("coordinator", "admin"))):
    tickets = list_ticket_query(db, user).order_by(Ticket.created_at.desc()).all()
    output = io.StringIO()
    writer = csv.writer(output, delimiter=";")
    writer.writerow(["Номер", "Тема", "Категория", "Приоритет", "Статус", "Заявитель", "Исполнитель", "Создана", "Срок решения", "Решение"])
    for t in tickets:
        writer.writerow([
            t.number, t.subject, t.category.name, t.priority, STATUS_LABELS.get(t.status, t.status),
            t.requester.name, t.assignee.name if t.assignee else "", t.created_at.isoformat(),
            t.resolution_deadline.isoformat() if t.resolution_deadline else "", t.resolution or "",
        ])
    content = "\\ufeff" + output.getvalue()
    return StreamingResponse(
        iter([content]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=smem-tickets-report.csv"},
    )


@app.get("/api/admin/users")
def admin_users(db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    users = db.query(User).options(selectinload(User.roles)).order_by(User.name).all()
    return [user_payload(item) for item in users]


@app.post("/api/admin/users", status_code=201)
def create_user(body: UserCreateBody, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    email = body.email.lower().strip()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(409, "Пользователь с таким email уже существует")
    roles = db.query(Role).filter(Role.code.in_(body.roles)).all()
    if len(roles) != len(set(body.roles)):
        raise HTTPException(422, "Указана неизвестная роль")
    created = User(
        name=body.name.strip(), email=email, password_hash=hash_password(body.password),
        department=body.department, roles=roles,
    )
    db.add(created)
    audit(db, "USER_CREATED", user.id, None, {"email": email, "roles": body.roles})
    db.commit()
    db.refresh(created)
    return user_payload(created)


@app.patch("/api/admin/users/{user_id}")
def update_user(user_id: str, body: UserUpdateBody, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    target = db.query(User).options(selectinload(User.roles)).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(404, "Пользователь не найден")
    if body.name is not None:
        target.name = body.name.strip()
    if body.department is not None:
        target.department = body.department
    if body.is_active is not None:
        if target.id == user.id and not body.is_active:
            raise HTTPException(422, "Нельзя отключить собственную учетную запись")
        target.is_active = body.is_active
    if body.roles is not None:
        roles = db.query(Role).filter(Role.code.in_(body.roles)).all()
        if len(roles) != len(set(body.roles)):
            raise HTTPException(422, "Указана неизвестная роль")
        requested_codes = set(body.roles)
        current_codes = role_codes(target)
        if target.id == user.id and "admin" in current_codes and "admin" not in requested_codes:
            raise HTTPException(422, "Нельзя снять роль администратора со своей учетной записи")
        if "admin" in current_codes and "admin" not in requested_codes:
            active_admins = [
                person for person in db.query(User).options(selectinload(User.roles)).filter(User.is_active.is_(True)).all()
                if "admin" in role_codes(person) and person.id != target.id
            ]
            if not active_admins:
                raise HTTPException(409, "Нельзя удалить последнюю активную учетную запись администратора")
        target.roles = roles
    audit(db, "USER_UPDATED", user.id, None, {"user_id": target.id})
    db.commit()
    return user_payload(target)


@app.get("/api/admin/tickets/{ticket_id}/llm-debug")
def admin_ticket_llm_debug(
    ticket_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin")),
):
    if not config_values(db)["debug_enabled"]:
        return {"enabled": False, "events": []}
    ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(404, "Заявка не найдена")
    events = (
        db.query(AuditLog)
        .filter(
            AuditLog.ticket_id == ticket_id,
            AuditLog.action.like("LLM_DEBUG_%"),
        )
        .order_by(AuditLog.created_at.asc())
        .limit(100)
        .all()
    )
    return {
        "enabled": True,
        "events": [
            {
                "id": item.id,
                "action": item.action,
                "created_at": item.created_at.isoformat(),
                "details": item.details or {},
            }
            for item in events
        ],
    }


@app.get("/api/admin/config")
def get_admin_config(db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    cfg = config_values(db)
    return {
        "base_url": cfg["base_url"], "model": cfg["model"], "timeout": cfg["timeout"],
        "enabled": cfg["enabled"],
        "debug_enabled": cfg["debug_enabled"],
        "api_key_configured": bool(cfg["api_key"]),
    }


@app.put("/api/admin/config")
def update_admin_config(body: LLMConfigBody, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    row = db.query(ConfigEntry).filter(ConfigEntry.key == "llm").first()
    values = dict(row.value) if row else {}
    values.update({
        "base_url": body.base_url.strip(), "model": body.model.strip(),
        "timeout": body.timeout, "enabled": body.enabled,
    })
    if body.api_key:
        values["api_key"] = body.api_key
    if row:
        row.value = values
    else:
        db.add(ConfigEntry(key="llm", value=values))
    audit(db, "LLM_CONFIG_UPDATED", user.id, None, {"base_url": body.base_url, "model": body.model, "enabled": body.enabled})
    db.commit()
    return {"ok": True}


@app.post("/api/admin/config/test")
def test_llm_config(db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    cfg = config_values(db)
    if not cfg["base_url"] or not cfg["model"]:
        raise HTTPException(422, "Сначала укажите адрес API и название модели")
    base = cfg["base_url"].rstrip("/")
    endpoint = base if base.endswith("/chat/completions") else base + "/chat/completions"
    headers = {"Content-Type": "application/json"}
    if cfg["api_key"]:
        headers["Authorization"] = "Bearer " + cfg["api_key"]
    try:
        import httpx
        test_tool = [{
            "type": "function",
            "function": {
                "name": "search_knowledge_base",
                "description": "Test tool call used to verify the model's tool-calling support.",
                "parameters": {
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                    "required": ["query"],
                    "additionalProperties": False,
                },
            },
        }]
        with httpx.Client(timeout=cfg["timeout"]) as client:
            response = client.post(endpoint, headers=headers, json={
                "model": cfg["model"],
                "messages": [
                    {"role": "system", "content": "Для проверки обязательно вызови инструмент search_knowledge_base."},
                    {"role": "user", "content": "Вызови search_knowledge_base с query='проверка подключения'."},
                ],
                "tools": test_tool,
                "tool_choice": "auto",
                "temperature": 0,
            })
            response.raise_for_status()
            data = response.json()
        message = (data.get("choices") or [{}])[0].get("message") or {}
        tool_calls = message.get("tool_calls") or []
        tool_supported = any(
            (call.get("function") or {}).get("name") == "search_knowledge_base"
            for call in tool_calls
        )
        if not tool_supported:
            raise HTTPException(
                502,
                "API доступен, но модель не вызвала инструмент search_knowledge_base. "
                "Проверьте поддержку tool calling и совместимый chat template.",
            )
        return {"ok": True, "message": "Подключение работает, модель умеет вызывать поиск по базе знаний"}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, "Не удалось связаться с LLM API: %s" % str(exc)[:300])


@app.get("/api/admin/sla")
def get_sla(db: Session = Depends(get_db), user: User = Depends(require_roles("coordinator", "admin"))):
    return [
        {"priority": s.priority, "response_minutes": s.response_minutes, "resolution_minutes": s.resolution_minutes}
        for s in db.query(SLA).order_by(SLA.priority).all()
    ]


@app.put("/api/admin/sla/{priority}")
def update_sla(priority: str, body: SLABody, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    if priority not in PRIORITY_LABELS:
        raise HTTPException(404, "Неизвестный приоритет")
    rule = db.query(SLA).filter(SLA.priority == priority).first()
    if not rule:
        rule = SLA(priority=priority, response_minutes=body.response_minutes, resolution_minutes=body.resolution_minutes)
        db.add(rule)
    else:
        rule.response_minutes, rule.resolution_minutes = body.response_minutes, body.resolution_minutes
    audit(db, "SLA_UPDATED", user.id, None, {"priority": priority})
    db.commit()
    return {"priority": priority, "response_minutes": rule.response_minutes, "resolution_minutes": rule.resolution_minutes}


@app.get("/api/admin/competencies")
def list_competencies(db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    rows = db.query(Competency, User, Category).join(
        User, Competency.user_id == User.id
    ).join(
        Category, Competency.category_id == Category.id
    ).order_by(User.name, Category.name).all()
    return [
        {
            "user_id": competency.user_id,
            "user_name": person.name,
            "category_id": competency.category_id,
            "category_name": category.name,
            "score": competency.score,
        }
        for competency, person, category in rows
    ]


@app.post("/api/admin/competencies")
def set_competency(body: CompetencyBody, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    target = db.query(User).filter(User.id == body.user_id).first()
    category = db.query(Category).filter(Category.id == body.category_id).first()
    if not target or not category or "specialist" not in role_codes(target):
        raise HTTPException(422, "Укажите специалиста и существующую категорию")
    item = db.query(Competency).filter(Competency.user_id == body.user_id, Competency.category_id == body.category_id).first()
    if item:
        item.score = body.score
    else:
        db.add(Competency(user_id=body.user_id, category_id=body.category_id, score=body.score))
    db.commit()
    return {"ok": True}


@app.get("/api/admin/audit")
def audit_events(limit: int = 100, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    rows = db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(min(max(limit, 1), 500)).all()
    return [
        {"id": row.id, "actor_id": row.actor_id, "ticket_id": row.ticket_id,
         "action": row.action, "details": row.details, "created_at": row.created_at.isoformat()}
        for row in rows
    ]
