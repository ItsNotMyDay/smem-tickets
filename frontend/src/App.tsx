import { useEffect, useMemo, useRef, useState } from "react";
import React from "react";
import {
  Activity, AlertCircle, ArrowLeft, ArrowUpRight, Bell, BookOpen, Check,
  CheckCheck, ChevronDown, CircleHelp, Clock3, Download, FileText, Filter,
  Gauge, Headphones, LayoutDashboard, LifeBuoy, LogOut, Paperclip, Plus,
  Search, Send, Settings2, ShieldCheck, Sparkles, Ticket, Users, X
} from "lucide-react";
import { api, downloadFile, formatDate, jsonBody, setToken } from "./api";

type User = {
  id: string; name: string; email: string; department?: string; is_active?: boolean;
  roles: { code: string; name: string }[];
};
type Category = { id: string; code: string; name: string };
type TicketItem = {
  id: string; number: string; subject: string; category: string;
  priority: string; priority_label: string; status: string; status_label: string;
  requester: string; assignee: string; created_at: string;
  resolution_deadline?: string; requested_deadline?: string; llm_unavailable?: boolean;
};
type TicketDetail = any;
type NotificationItem = { id: string; ticket_id?: string; title: string; message: string; is_read: boolean; created_at: string };
type Summary = {
  total: number; statuses: Record<string, number>; priorities: Record<string, number>;
  average_resolution_minutes?: number | null; overdue: number;
  by_category: Record<string, number>; by_assignee: Record<string, number>;
};

const statusNames: Record<string, string> = {
  NEW: "Новая", IN_PROGRESS: "В работе", WAITING: "Ожидание",
  RESOLVED: "Решена", CLOSED: "Закрыта", RETURNED: "Возвращена"
};
const priorityNames: Record<string, string> = {
  P1: "Критический", P2: "Высокий", P3: "Средний", P4: "Низкий"
};

function rolesOf(user: User) { return new Set(user.roles.map((role) => role.code)); }
function isManager(user: User) {
  const roles = rolesOf(user);
  return roles.has("admin") || roles.has("coordinator");
}

function Login({ onLogin }: { onLogin: (token: string, user: User) => void }) {
  const [email, setEmail] = useState("admin@local.test");
  const [password, setPassword] = useState("ChangeMeNow!");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault(); setError(""); setBusy(true);
    try {
      const result = await api<{ access_token: string; user: User }>("/auth/login", {
        method: "POST", body: jsonBody({ email, password })
      });
      setToken(result.access_token);
      onLogin(result.access_token, result.user);
    } catch (e) { setError(e instanceof Error ? e.message : "Не удалось выполнить вход"); }
    finally { setBusy(false); }
  }

  return (
    <div className="login-shell">
      <div className="login-visual">
        <div className="brand-lockup"><span className="brand-mark"><Headphones size={22} /></span><span>SMEM <b>TICKETS</b></span></div>
        <div className="login-message">
          <div className="eyebrow light"><span className="eyebrow-dot" /> Единое окно ИТ-поддержки</div>
          <h1>Техническая поддержка, которая <em>не теряет</em> запросы.</h1>
          <p>Заявки, база знаний и интеллектуальная первая линия — в одном рабочем пространстве.</p>
          <div className="login-proof">
            <div><b>01</b><span>Регистрация<br />обращений</span></div>
            <div><b>02</b><span>Умная<br />маршрутизация</span></div>
            <div><b>03</b><span>Контроль<br />исполнения</span></div>
          </div>
        </div>
        <div className="login-foot">Внутренний сервис · ГК «Строймет»</div>
      </div>
      <div className="login-panel">
        <form className="login-form" onSubmit={submit}>
          <div className="mobile-brand"><span className="brand-mark"><Headphones size={20} /></span><b>SMEM TICKETS</b></div>
          <div className="eyebrow muted">Добро пожаловать</div>
          <h2>Вход в систему</h2>
          <p>Используйте корпоративную учетную запись.</p>
          <label>Корпоративная почта<input type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required /></label>
          <label>Пароль<input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required /></label>
          {error && <div className="error-box"><AlertCircle size={16} />{error}</div>}
          <button className="button primary wide" disabled={busy}>{busy ? "Выполняется вход…" : "Войти"}<ArrowUpRight size={17} /></button>
          <div className="login-note"><ShieldCheck size={15} /> Доступ предоставляется администратором системы.</div>
        </form>
      </div>
    </div>
  );
}

function StatCard({ icon: Icon, label, value, note, tone = "" }: any) {
  return <div className="stat-card"><div className={"stat-icon " + tone}><Icon size={18} /></div><div className="stat-copy"><span>{label}</span><strong>{value}</strong><small>{note}</small></div></div>;
}
function StatusBadge({ status }: { status: string }) {
  return <span className={"status-badge status-" + status.toLowerCase()}><i />{statusNames[status] || status}</span>;
}
function PriorityBadge({ priority }: { priority: string }) {
  return <span className={"priority-badge priority-" + priority.toLowerCase()}>{priority} · {priorityNames[priority] || priority}</span>;
}

function Dashboard({ summary, tickets, onOpen, onCreate }: {
  summary: Summary | null; tickets: TicketItem[]; onOpen: (id: string) => void; onCreate: () => void;
}) {
  const latest = tickets.slice(0, 5);
  const statusTotal = summary ? Object.values(summary.statuses).reduce((a, b) => a + b, 0) : 0;
  const active = summary ? (summary.statuses.NEW || 0) + (summary.statuses.IN_PROGRESS || 0) + (summary.statuses.WAITING || 0) + (summary.statuses.RETURNED || 0) : 0;
  const done = summary ? (summary.statuses.RESOLVED || 0) + (summary.statuses.CLOSED || 0) : 0;
  return (
    <div className="page-stack">
      <section className="welcome-panel">
        <div>
          <div className="eyebrow light"><Sparkles size={14} /> Рабочее пространство поддержки</div>
          <h1>Порядок в обращениях.<br /><em>Время на важное.</em></h1>
          <p>Все обращения команды — в единой очереди, с понятными сроками и историей решения.</p>
          <button className="button bright" onClick={onCreate}><Plus size={17} /> Создать заявку</button>
        </div>
        <div className="welcome-art" aria-hidden="true">
          <div className="orbit orbit-one" /><div className="orbit orbit-two" />
          <div className="orbit-core"><LifeBuoy size={47} strokeWidth={1.3} /></div>
          <span className="orbit-tag tag-one"><Check size={13} /> SLA под контролем</span>
          <span className="orbit-tag tag-two"><Sparkles size={13} /> AI · первая линия</span>
        </div>
      </section>
      <div className="stat-grid">
        <StatCard icon={Ticket} label="Всего заявок" value={summary?.total ?? "—"} note="В доступной очереди" tone="blue" />
        <StatCard icon={Activity} label="Активные" value={active} note="Требуют внимания" tone="orange" />
        <StatCard icon={CheckCheck} label="Решены / закрыты" value={done} note={statusTotal ? Math.round(done / statusTotal * 100) + "% от всех" : "Нет данных"} tone="green" />
        <StatCard icon={AlertCircle} label="Нарушения SLA" value={summary?.overdue ?? "—"} note="Срок решения истёк" tone="red" />
      </div>
      <div className="dashboard-grid">
        <section className="surface-card recent-card">
          <div className="section-heading"><div><span className="eyebrow muted">Последние обращения</span><h2>Заявки в работе</h2></div><button className="text-button" onClick={() => onOpen("")}>Все заявки <ArrowUpRight size={15} /></button></div>
          {latest.length ? <TicketTable tickets={latest} onOpen={onOpen} compact /> : <EmptyState title="Пока нет заявок" text="Создайте первое обращение, чтобы начать работу." />}
        </section>
        <section className="surface-card insights-card">
          <div className="section-heading"><div><span className="eyebrow muted">Состояние очереди</span><h2>Распределение</h2></div><Gauge size={19} className="heading-icon" /></div>
          <div className="progress-list">
            <ProgressRow label="Новые" value={summary?.statuses.NEW || 0} total={statusTotal} tone="blue" />
            <ProgressRow label="В работе" value={summary?.statuses.IN_PROGRESS || 0} total={statusTotal} tone="orange" />
            <ProgressRow label="Ожидание" value={summary?.statuses.WAITING || 0} total={statusTotal} tone="violet" />
            <ProgressRow label="Решены" value={summary?.statuses.RESOLVED || 0} total={statusTotal} tone="green" />
            <ProgressRow label="Закрыты" value={summary?.statuses.CLOSED || 0} total={statusTotal} tone="gray" />
          </div>
          <div className="insight-foot"><Clock3 size={15} /> Среднее время решения: <b>{summary?.average_resolution_minutes != null ? Math.round(summary.average_resolution_minutes / 60) + " ч" : "нет данных"}</b></div>
        </section>
      </div>
    </div>
  );
}

function ProgressRow({ label, value, total, tone }: { label: string; value: number; total: number; tone: string }) {
  return <div className="progress-row"><div><span>{label}</span><b>{value}</b></div><div className="progress-track"><span className={"progress-fill " + tone} style={{ width: (total ? value / total * 100 : 0) + "%" }} /></div></div>;
}
function EmptyState({ title, text }: { title: string; text: string }) {
  return <div className="empty-state"><div><CircleHelp size={22} /></div><b>{title}</b><span>{text}</span></div>;
}
function TicketTable({ tickets, onOpen, compact = false }: { tickets: TicketItem[]; onOpen: (id: string) => void; compact?: boolean }) {
  return <div className={"ticket-table-wrap " + (compact ? "compact" : "")}><table className="ticket-table">
    <thead><tr><th>Заявка</th><th>Категория</th><th>Приоритет</th><th>Статус</th><th>{compact ? "Создана" : "Исполнитель"}</th></tr></thead>
    <tbody>{tickets.map((ticket) => <tr key={ticket.id} onClick={() => onOpen(ticket.id)}>
      <td><div className="ticket-cell"><b>{ticket.number}</b><span>{ticket.subject}</span>{ticket.llm_unavailable && <small className="muted-warning"><AlertCircle size={12} /> AI недоступен</small>}</div></td>
      <td><span className="category-text">{ticket.category}</span></td><td><PriorityBadge priority={ticket.priority} /></td><td><StatusBadge status={ticket.status} /></td>
      <td className="muted-cell">{compact ? formatDate(ticket.created_at) : ticket.assignee}</td>
    </tr>)}</tbody>
  </table></div>;
}

function TicketList({ tickets, onOpen }: { tickets: TicketItem[]; onOpen: (id: string) => void }) {
  const [search, setSearch] = useState(""); const [status, setStatus] = useState("ALL"); const [priority, setPriority] = useState("ALL");
  const filtered = useMemo(() => tickets.filter((t) => {
    const term = search.toLowerCase();
    return (!term || (t.number + " " + t.subject + " " + t.category).toLowerCase().includes(term))
      && (status === "ALL" || t.status === status) && (priority === "ALL" || t.priority === priority);
  }), [tickets, search, status, priority]);
  return <div className="page-stack">
    <div className="page-heading"><div><span className="eyebrow muted">Единый реестр</span><h1>Заявки</h1><p>История обращений, исполнители и сроки выполнения.</p></div><div className="heading-actions"><span className="count-chip">{filtered.length} заявок</span></div></div>
    <section className="surface-card list-card"><div className="filter-toolbar">
      <div className="search-field"><Search size={16} /><input placeholder="Поиск по номеру, теме или категории" value={search} onChange={(e) => setSearch(e.target.value)} /></div>
      <div className="filter-control"><Filter size={15} /><select value={status} onChange={(e) => setStatus(e.target.value)}><option value="ALL">Все статусы</option>{Object.entries(statusNames).map(([key, name]) => <option key={key} value={key}>{name}</option>)}</select></div>
      <div className="filter-control"><select value={priority} onChange={(e) => setPriority(e.target.value)}><option value="ALL">Все приоритеты</option>{Object.entries(priorityNames).map(([key, name]) => <option key={key} value={key}>{key} · {name}</option>)}</select></div>
    </div>
    {filtered.length ? <TicketTable tickets={filtered} onOpen={onOpen} /> : <EmptyState title="Ничего не найдено" text="Измените фильтры или создайте новую заявку." />}
    </section>
  </div>;
}

function NewTicket({ onCancel, onSubmit }: {
  onCancel: () => void; onSubmit: (data: FormData) => Promise<void>;
}) {
  const [subject, setSubject] = useState(""); const [description, setDescription] = useState("");
  const [files, setFiles] = useState<File[]>([]); const [busy, setBusy] = useState(false); const [error, setError] = useState("");
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setError(""); setBusy(true);
    const form = new FormData();
    form.set("subject", subject); form.set("description", description);
    files.forEach((file) => form.append("files", file));
    try { await onSubmit(form); } catch (e) { setError(e instanceof Error ? e.message : "Не удалось создать заявку"); }
    finally { setBusy(false); }
  }
  return <div className="page-stack">
    <div className="page-heading"><div><span className="eyebrow muted">Новое обращение</span><h1>Создать заявку</h1><p>Опишите проблему — система зарегистрирует обращение и направит его на первую линию.</p></div><button className="button secondary" onClick={onCancel}><ArrowLeft size={16} /> Назад</button></div>
    <form className="surface-card form-card" onSubmit={submit}>
      <div className="form-section-title"><span>01</span><div><b>Описание проблемы</b><small>Укажите тему и подробности. Категорию, приоритет и сроки определит AI.</small></div></div>
      <label className="field-label">Тема обращения *<input maxLength={200} required placeholder="Например: Не подключается принтер в отделе продаж" value={subject} onChange={(e) => setSubject(e.target.value)} /></label>
      <label className="field-label">Подробное описание *<textarea required rows={6} placeholder="Что произошло? Когда проблема появилась? Какие действия уже предпринимались?" value={description} onChange={(e) => setDescription(e.target.value)} /></label>
      <div className="notice info"><ShieldCheck size={16} /><span>После отправки AI определит категорию и приоритет, рассчитает сроки по SLA, при необходимости найдёт инструкцию в базе знаний или передаст заявку специалисту.</span></div>
      <label className="upload-zone"><input type="file" multiple onChange={(e) => {
        const selected = Array.from(e.target.files || []); setFiles(selected.slice(0, 5));
        if (selected.length > 5) setError("Добавлены первые пять файлов.");
      }} /><Paperclip size={18} /><b>Прикрепить файлы</b><span>До 5 файлов, не более 10 Мбайт каждый</span>{files.length > 0 && <small>{files.map((f) => f.name).join(" · ")}</small>}</label>
      {error && <div className="error-box"><AlertCircle size={16} />{error}</div>}
      <div className="form-footer"><span><ShieldCheck size={15} /> После отправки заявке присваивается уникальный номер.</span><div><button type="button" className="button secondary" onClick={onCancel}>Отмена</button><button className="button primary" disabled={busy || !subject.trim() || !description.trim()}>{busy ? "Отправка…" : "Отправить заявку"}<ArrowUpRight size={16} /></button></div></div>
    </form>
  </div>;
}
function TicketDetailView({ ticket, currentUser, onBack, onRefresh, onStatus, onFeedback, onSend }: {
  ticket: TicketDetail; currentUser: User; onBack: () => void; onRefresh: () => void;
  onStatus: (body: any) => Promise<void>; onFeedback: (body: any) => Promise<void>; onSend: (content: string) => Promise<void>;
}) {
  const [message, setMessage] = useState(""); const [resolution, setResolution] = useState(ticket.resolution || "");
  const [busy, setBusy] = useState(false);
  const roles = rolesOf(currentUser);
  const requester = ticket.requester?.id === currentUser.id;
  const specialist = roles.has("specialist") || isManager(currentUser);
  const canWork = specialist && (!ticket.assignee || ticket.assignee.id === currentUser.id || isManager(currentUser));
  const pendingQuestions = (ticket.questions || []).filter((q: any) => !q.answer);
  const triagePending = ticket.status === "NEW" && ticket.messages?.length === 1
    && ticket.messages[0]?.author_type === "SYSTEM"
    && String(ticket.messages[0]?.content || "").includes("AI определяет категорию");
  async function run(action: () => Promise<void>) { setBusy(true); try { await action(); } finally { setBusy(false); } }
  return <div className="page-stack">
    <div className="detail-topline"><button className="back-link" onClick={onBack}><ArrowLeft size={16} /> Все заявки</button><button className="icon-button" title="Обновить" onClick={onRefresh}><Activity size={17} /></button></div>
    <div className="detail-layout">
      <main className="detail-main">
        <section className="surface-card detail-card">
          <div className="detail-meta"><span className="ticket-number">{ticket.number}</span><StatusBadge status={ticket.status} /><PriorityBadge priority={ticket.priority} /></div>
          <h1>{ticket.subject}</h1>
          <div className="detail-subline"><span>{ticket.category.name}</span><span>Создана {formatDate(ticket.created_at)}</span></div>
          <p className="ticket-description">{ticket.description}</p>
          {triagePending && <div className="notice info"><Sparkles size={16} /><span>AI анализирует обращение: определяет категорию и приоритет, рассчитывает SLA и проверяет базу знаний. Карточка обновится автоматически.</span></div>}
          {ticket.attachments?.length > 0 && <div className="attachments"><b>Вложения</b>{ticket.attachments.map((file: any) => <button key={file.id} className="attachment-link" onClick={() => downloadFile(file.url, file.name)}><FileText size={15} />{file.name}<Download size={13} /></button>)}</div>}
          {ticket.llm_unavailable && <div className="notice warning"><AlertCircle size={16} /><span>AI не завершил автоматическую обработку. Заявка передана специалисту.</span></div>}
          {ticket.status === "WAITING" && ticket.waiting_reason && <div className="notice info"><Clock3 size={16} /><span>{ticket.waiting_reason}{ticket.waiting_until ? " · плановый срок " + formatDate(ticket.waiting_until) : ""}</span></div>}
        </section>
        <section className="surface-card conversation-card">
          <div className="section-heading"><div><span className="eyebrow muted">История взаимодействия</span><h2>Обсуждение</h2></div><span className="count-chip">{ticket.messages?.length || 0} сообщений</span></div>
          <div className="message-list">{(ticket.messages || []).map((item: any) => <div key={item.id} className={"message-item " + (item.author_type === "USER" || item.author_type === "IT_SPECIALIST" ? "message-human" : "message-system")}>
            <div className="message-avatar">{item.author_type === "LLM" ? <Sparkles size={15} /> : item.author_type === "SYSTEM" ? <Activity size={15} /> : <Users size={15} />}</div>
            <div className="message-body"><div className="message-head"><b>{item.author}</b><time>{formatDate(item.created_at)}</time></div><p>{item.content}</p></div>
          </div>)}</div>
          {pendingQuestions.length > 0 && requester && <div className="questions-box"><b>Нужно уточнить</b>{pendingQuestions.map((q: any) => <p key={q.id}>{q.position}. {q.question}</p>)}</div>}
          {ticket.status !== "CLOSED" && <form className="message-form" onSubmit={async (e) => { e.preventDefault(); if (!message.trim()) return; await run(async () => { await onSend(message.trim()); setMessage(""); }); }}>
            <textarea rows={2} placeholder="Напишите сообщение по заявке…" value={message} onChange={(e) => setMessage(e.target.value)} /><button className="button primary" disabled={busy || !message.trim()}><Send size={15} /> Отправить</button>
          </form>}
        </section>
      </main>
      <aside className="detail-aside">
        <section className="surface-card side-card"><div className="section-heading"><h3>Карточка заявки</h3></div>
          <InfoLine label="Заявитель" value={ticket.requester?.name} /><InfoLine label="Исполнитель" value={ticket.assignee?.name || "Не назначен"} />
          <InfoLine label="Ответить до" value={formatDate(ticket.first_response_deadline)} />
          <InfoLine label="Срок решения (SLA)" value={formatDate(ticket.resolution_deadline)} /><InfoLine label="Возвраты" value={String(ticket.returned_count || 0)} />
          {ticket.previous_request_id && <InfoLine label="Предыдущая заявка" value={ticket.previous_request_id.slice(0, 8)} />}
        </section>
        {requester && ticket.status === "RESOLVED" && <section className="surface-card side-card action-card"><span className="eyebrow muted">Проверьте результат</span><h3>Проблема устранена?</h3><p>После подтверждения заявка будет закрыта. Её также можно вернуть на доработку.</p>
          <button className="button primary wide" disabled={busy} onClick={() => run(() => onFeedback({ decision: "confirm" }))}><Check size={16} /> Подтвердить решение</button>
          <button className="button secondary wide" disabled={busy} onClick={() => { const comment = window.prompt("Что осталось исправить?"); if (comment !== null) run(() => onFeedback({ decision: "return", comment })); }}>Вернуть на доработку</button>
        </section>}
        {canWork && <section className="surface-card side-card action-card"><span className="eyebrow muted">Действия исполнителя</span><h3>Управление заявкой</h3>
          {(ticket.status === "NEW" || ticket.status === "RETURNED") && <button className="button primary wide" disabled={busy} onClick={() => run(() => onStatus({ status: "IN_PROGRESS" }))}><Check size={16} /> Взять в работу</button>}
          {ticket.status === "IN_PROGRESS" && <>
            <button className="button secondary wide" disabled={busy} onClick={() => { const reason = window.prompt("Причина ожидания (ответ заявителя, оборудование и т. п.)"); if (reason) run(() => onStatus({ status: "WAITING", reason })); }}><Clock3 size={16} /> Перевести в ожидание</button>
            <label className="field-label resolution-label">Результат решения<textarea rows={4} value={resolution} onChange={(e) => setResolution(e.target.value)} placeholder="Что было сделано для устранения проблемы?" /></label>
            <button className="button primary wide" disabled={busy || resolution.trim().length < 3} onClick={() => run(() => onStatus({ status: "RESOLVED", resolution }))}><CheckCheck size={16} /> Отметить решенной</button>
          </>}
          {ticket.status === "RESOLVED" && <button className="button secondary wide" disabled={busy} onClick={() => run(() => api("/tickets/" + ticket.id + "/knowledge-suggestion", { method: "POST" }).then(() => onRefresh()))}><BookOpen size={16} /> Предложить в базу знаний</button>}
          {ticket.status === "WAITING" && <button className="button primary wide" disabled={busy} onClick={() => run(() => onStatus({ status: "IN_PROGRESS" }))}><Activity size={16} /> Возобновить работу</button>}
        </section>}
      </aside>
    </div>
  </div>;
}
function InfoLine({ label, value }: { label: string; value?: string }) {
  return <div className="info-line"><span>{label}</span><b>{value || "—"}</b></div>;
}

function KnowledgePage({ canEdit, canPublish, currentUserId }: {
  canEdit: boolean; canPublish: boolean; currentUserId: string;
}) {
  const [entries, setEntries] = useState<any[]>([]);
  const [query, setQuery] = useState("");
  const [formOpen, setFormOpen] = useState(false);
  const [categories, setCategories] = useState<Category[]>([]);
  const [editingId, setEditingId] = useState("");
  const [form, setForm] = useState({ title: "", category_id: "", problem: "", resolution: "", keywords: "", steps: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function load() {
    const [data, cats] = await Promise.all([api<any[]>("/knowledge"), api<Category[]>("/catalog/categories")]);
    setEntries(data);
    setCategories(cats);
    if (!form.category_id && cats[0]) setForm((v) => ({ ...v, category_id: cats[0].id }));
  }

  useEffect(() => { load().catch((e) => setError(e.message)); }, []);

  const filtered = entries.filter((entry) =>
    (entry.title + " " + entry.problem + " " + entry.keywords).toLowerCase().includes(query.toLowerCase())
  );

  function resetForm() {
    setEditingId("");
    setForm({ title: "", category_id: categories[0]?.id || "", problem: "", resolution: "", keywords: "", steps: "" });
    setFormOpen(false);
  }

  function editEntry(entry: any) {
    setEditingId(entry.id);
    setForm({
      title: entry.title,
      category_id: entry.category.id,
      problem: entry.problem,
      resolution: entry.resolution,
      keywords: entry.keywords || "",
      steps: (entry.steps || []).join("\n")
    });
    setFormOpen(true);
    setError("");
  }

  async function save(status: string) {
    setBusy(true);
    setError("");
    const payload = {
      ...form,
      status,
      steps: form.steps.split("\n").map((s) => s.trim()).filter(Boolean)
    };
    try {
      await api(editingId ? "/knowledge/" + editingId : "/knowledge", {
        method: editingId ? "PUT" : "POST",
        body: jsonBody(payload)
      });
      resetForm();
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось сохранить статью");
    } finally {
      setBusy(false);
    }
  }

  async function publishEntry(entry: any) {
    setBusy(true);
    setError("");
    try {
      await api("/knowledge/" + entry.id, {
        method: "PUT",
        body: jsonBody({
          title: entry.title,
          category_id: entry.category.id,
          problem: entry.problem,
          resolution: entry.resolution,
          keywords: entry.keywords || "",
          steps: entry.steps || [],
          status: "PUBLISHED"
        })
      });
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось опубликовать статью");
    } finally {
      setBusy(false);
    }
  }

  async function deleteEntry(entry: any) {
    if (!window.confirm("Удалить статью «" + entry.title + "»?")) return;
    setBusy(true);
    setError("");
    try {
      await api("/knowledge/" + entry.id, { method: "DELETE" });
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось удалить статью");
    } finally {
      setBusy(false);
    }
  }

  return <div className="page-stack">
    <div className="page-heading">
      <div><span className="eyebrow muted">Центр решений</span><h1>База знаний</h1><p>Проверенные инструкции по типовым обращениям.</p></div>
      {canEdit && <button className="button primary" onClick={() => { resetForm(); setFormOpen(true); }}><Plus size={16} /> Новая статья</button>}
    </div>

    {formOpen && <section className="surface-card form-card knowledge-form">
      <div className="section-heading">
        <h2>{editingId ? "Редактирование статьи" : "Новая запись"}</h2>
        <button className="icon-button" onClick={resetForm}><X size={17} /></button>
      </div>
      <label className="field-label">Заголовок<input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} /></label>
      <label className="field-label">Категория<select value={form.category_id} onChange={(e) => setForm({ ...form, category_id: e.target.value })}>{categories.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
      <label className="field-label">Описание проблемы<textarea rows={3} value={form.problem} onChange={(e) => setForm({ ...form, problem: e.target.value })} /></label>
      <label className="field-label">Пошаговое решение<textarea rows={4} value={form.steps} onChange={(e) => setForm({ ...form, steps: e.target.value })} placeholder="Каждый шаг с новой строки" /></label>
      <label className="field-label">Итоговое решение для ассистента<textarea rows={3} value={form.resolution} onChange={(e) => setForm({ ...form, resolution: e.target.value })} /></label>
      <label className="field-label">Ключевые слова<input value={form.keywords} onChange={(e) => setForm({ ...form, keywords: e.target.value })} placeholder="принтер, драйвер, печать" /></label>
      {error && <div className="error-box"><AlertCircle size={15} />{error}</div>}
      <div className="form-footer">
        <span>{canPublish ? "Администратор может сразу опубликовать запись." : "Новая запись сохраняется как черновик."}</span>
        <div>
          <button className="button secondary" onClick={() => save("DRAFT")} disabled={busy}>Сохранить черновик</button>
          {canPublish && <button className="button primary" onClick={() => save("PUBLISHED")} disabled={busy}>Опубликовать</button>}
        </div>
      </div>
    </section>}

    <section className="surface-card knowledge-card">
      <div className="filter-toolbar">
        <div className="search-field"><Search size={16} /><input placeholder="Поиск по базе знаний" value={query} onChange={(e) => setQuery(e.target.value)} /></div>
        <span className="count-chip">{filtered.length} материалов</span>
      </div>
      {error && !formOpen && <div className="error-box"><AlertCircle size={15} />{error}</div>}
      {filtered.length ? <div className="knowledge-grid">{filtered.map((entry) => {
        const canEditEntry = canPublish || (entry.created_by === currentUserId && entry.status === "DRAFT");
        return <article className="knowledge-item" key={entry.id}>
          <div className="knowledge-item-top">
            <span className="knowledge-category">{entry.category.name}</span>
            <span className={"publish-state " + entry.status.toLowerCase()}>{entry.status === "PUBLISHED" ? "Опубликовано" : "Черновик"}</span>
          </div>
          <h3>{entry.title}</h3>
          <p>{entry.problem}</p>
          <details>
            <summary>Посмотреть решение <ChevronDown size={14} /></summary>
            <div className="knowledge-resolution">
              {entry.steps?.length > 0 && <ol>{entry.steps.map((step: string, index: number) => <li key={index}>{step}</li>)}</ol>}
              <p>{entry.resolution}</p>
            </div>
          </details>
          <div className="knowledge-meta">
            <span><Activity size={13} /> Использовано {entry.usage_count} раз</span>
            <span>{formatDate(entry.updated_at)}</span>
          </div>
          {(canEditEntry || (canPublish && entry.status === "DRAFT")) && <div className="knowledge-actions">
            {canEditEntry && <button className="text-button" onClick={() => editEntry(entry)}>Редактировать</button>}
            {canPublish && entry.status === "DRAFT" && <button className="text-button" disabled={busy} onClick={() => publishEntry(entry)}>Опубликовать</button>}
            {canPublish && <button className="text-button danger-text" disabled={busy} onClick={() => deleteEntry(entry)}>Удалить</button>}
          </div>}
        </article>;
      })}</div> : <EmptyState title="Материалы не найдены" text="Попробуйте изменить поисковый запрос." />}
    </section>
  </div>;
}
function ReportsPage({ summary }: { summary: Summary | null }) {
  const entries = Object.entries(summary?.by_category || {}).sort((a, b) => b[1] - a[1]);
  const max = Math.max(1, ...entries.map(([, value]) => value));
  return <div className="page-stack">
    <div className="page-heading"><div><span className="eyebrow muted">Контроль показателей</span><h1>Аналитика</h1><p>Нагрузка, сроки и структура обращений по доступной очереди.</p></div>
      <button className="button secondary" onClick={async () => {
        try {
          const response = await fetch("/api/reports/export.csv", { headers: { Authorization: "Bearer " + (localStorage.getItem("smem_token") || "") } });
          if (!response.ok) throw new Error("Экспорт доступен руководителю");
          const blob = await response.blob(); const url = URL.createObjectURL(blob);
          const a = document.createElement("a"); a.href = url; a.download = "smem-tickets-report.csv"; a.click(); URL.revokeObjectURL(url);
        } catch (err) { alert(err instanceof Error ? err.message : "Ошибка экспорта"); }
      }}><Download size={16} /> Выгрузить CSV</button>
    </div>
    <div className="stat-grid three"><StatCard icon={Ticket} label="Всего обращений" value={summary?.total ?? "—"} note="За весь период" tone="blue" /><StatCard icon={Clock3} label="Среднее время решения" value={summary?.average_resolution_minutes != null ? (summary.average_resolution_minutes / 60).toFixed(1) + " ч" : "—"} note="Без периодов ожидания" tone="violet" /><StatCard icon={AlertCircle} label="Нарушения SLA" value={summary?.overdue ?? "—"} note="Просроченные заявки" tone="red" /></div>
    <div className="dashboard-grid">
      <section className="surface-card chart-card"><div className="section-heading"><div><span className="eyebrow muted">Классификация</span><h2>Заявки по категориям</h2></div></div>
        {entries.length ? <div className="horizontal-bars">{entries.map(([name, value]) => <div className="hbar-row" key={name}><span>{name}</span><div><i style={{ width: (value / max * 100) + "%" }} /></div><b>{value}</b></div>)}</div> : <EmptyState title="Нет статистики" text="Данные появятся после регистрации заявок." />}
      </section>
      <section className="surface-card chart-card"><div className="section-heading"><div><span className="eyebrow muted">Приоритеты</span><h2>Уровень критичности</h2></div></div>
        <div className="priority-stats">{Object.entries(priorityNames).map(([code, name]) => <div key={code}><div><PriorityBadge priority={code} /><b>{summary?.priorities?.[code] || 0}</b></div><small>{name}</small></div>)}</div>
      </section>
    </div>
  </div>;
}

function AdminPage() {
  const [config, setConfig] = useState<any>({ base_url: "", model: "", api_key: "", timeout: 120, enabled: false });
  const [users, setUsers] = useState<User[]>([]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [sla, setSla] = useState<any[]>([]);
  const [competencies, setCompetencies] = useState<any[]>([]);
  const [competency, setCompetency] = useState({ user_id: "", category_id: "", score: 1 });
  const [newUser, setNewUser] = useState({ name: "", email: "", password: "", roles: "employee" });
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function load() {
    const [cfg, list, rules, cats, matrix] = await Promise.all([
      api<any>("/admin/config"),
      api<User[]>("/admin/users"),
      api<any[]>("/admin/sla"),
      api<Category[]>("/catalog/categories"),
      api<any[]>("/admin/competencies")
    ]);
    setConfig({ ...cfg, api_key: "" });
    setUsers(list);
    setSla(rules);
    setCategories(cats);
    setCompetencies(matrix);
    setCompetency((value) => ({
      user_id: value.user_id || list.find((person) => person.roles.some((role) => role.code === "specialist"))?.id || "",
      category_id: value.category_id || cats[0]?.id || "",
      score: value.score
    }));
  }

  useEffect(() => { load().catch((e) => setError(e.message)); }, []);

  async function saveConfig() {
    setBusy(true); setError(""); setNotice("");
    try {
      await api("/admin/config", { method: "PUT", body: jsonBody(config) });
      setNotice("Параметры AI сохранены.");
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : "Ошибка сохранения"); }
    finally { setBusy(false); }
  }

  async function testConfig() {
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await api<any>("/admin/config/test", { method: "POST" });
      setNotice(result.message);
    } catch (e) { setError(e instanceof Error ? e.message : "Ошибка подключения"); }
    finally { setBusy(false); }
  }

  async function addUser(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError(""); setNotice("");
    try {
      await api("/admin/users", {
        method: "POST",
        body: jsonBody({ name: newUser.name, email: newUser.email, password: newUser.password, roles: [newUser.roles] })
      });
      setNewUser({ name: "", email: "", password: "", roles: "employee" });
      setNotice("Пользователь создан.");
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : "Не удалось создать пользователя"); }
    finally { setBusy(false); }
  }

  async function updateUser(person: User, body: any) {
    setBusy(true); setError(""); setNotice("");
    try {
      await api("/admin/users/" + person.id, { method: "PATCH", body: jsonBody(body) });
      setNotice("Права пользователя обновлены.");
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : "Ошибка обновления пользователя"); }
    finally { setBusy(false); }
  }

  async function saveSla(rule: any) {
    setBusy(true); setError(""); setNotice("");
    try {
      await api("/admin/sla/" + rule.priority, {
        method: "PUT",
        body: jsonBody({ response_minutes: Number(rule.response_minutes), resolution_minutes: Number(rule.resolution_minutes) })
      });
      setNotice("Нормативы SLA обновлены.");
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : "Не удалось сохранить SLA"); }
    finally { setBusy(false); }
  }

  async function saveCompetency(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError(""); setNotice("");
    try {
      await api("/admin/competencies", {
        method: "POST",
        body: jsonBody({ ...competency, score: Number(competency.score) })
      });
      setNotice("Компетенция сохранена.");
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : "Не удалось сохранить компетенцию"); }
    finally { setBusy(false); }
  }

  const specialists = users.filter((person) => person.roles.some((role) => role.code === "specialist"));

  return <div className="page-stack">
    <div className="page-heading"><div><span className="eyebrow muted">Управление системой</span><h1>Администрирование</h1><p>Учетные записи, SLA, матрица компетенций и локальный интеллектуальный сервис.</p></div></div>
    {notice && <div className="success-box"><Check size={16} />{notice}</div>}
    {error && <div className="error-box"><AlertCircle size={16} />{error}</div>}

    <section className="surface-card form-card">
      <div className="section-heading">
        <div><span className="eyebrow muted">OpenAI-compatible endpoint</span><h2><Sparkles size={19} /> Локальная языковая модель</h2></div>
        <span className={"publish-state " + (config.enabled ? "published" : "draft")}>{config.enabled ? "Включена" : "Отключена"}</span>
      </div>
      <div className="notice info"><ShieldCheck size={16} /><span>Модель должна поддерживать OpenAI-compatible tool calling: она сама вызывает поиск по опубликованной базе знаний и принимает решение о передаче специалисту.</span></div>
      <label className="toggle-line">
        <span><b>Использовать AI-первую линию</b><small>Если API недоступен или ответ не проходит проверку, конкретная заявка передается специалисту.</small></span>
        <input type="checkbox" checked={config.enabled} onChange={(e) => setConfig({ ...config, enabled: e.target.checked })} />
      </label>
      <label className="field-label">Базовый URL API<input placeholder="http://127.0.0.1:3000/v1" value={config.base_url} onChange={(e) => setConfig({ ...config, base_url: e.target.value })} /></label>
      <label className="field-label">Идентификатор модели<input placeholder="gemma-12b" value={config.model} onChange={(e) => setConfig({ ...config, model: e.target.value })} /></label>
      <label className="field-label">API key<input type="password" placeholder={config.api_key_configured ? "Ключ сохранён — введите новый, чтобы заменить" : "Оставьте пустым, если авторизация не нужна"} value={config.api_key} onChange={(e) => setConfig({ ...config, api_key: e.target.value })} /></label>
      <div className="form-two-col">
        <label className="field-label">Тайм-аут, секунд<input type="number" min="1" max="180" value={config.timeout} onChange={(e) => setConfig({ ...config, timeout: Number(e.target.value) })} /></label>
        
      </div>
      <div className="form-footer">
        <span>Ожидается POST /v1/chat/completions. Сначала сохраните параметры, затем проверьте соединение.</span>
        <div><button className="button secondary" disabled={busy} onClick={testConfig}>Проверить подключение</button><button className="button primary" disabled={busy} onClick={saveConfig}>Сохранить параметры</button></div>
      </div>
    </section>

    <section className="surface-card form-card">
      <div className="section-heading"><div><span className="eyebrow muted">Нормативы обслуживания</span><h2><Clock3 size={19} /> SLA по приоритетам</h2></div></div>
      <div className="sla-grid">
        {sla.map((rule) => <div className="sla-row" key={rule.priority}>
          <div><PriorityBadge priority={rule.priority} /></div>
          <label className="field-label">Первая реакция, мин<input type="number" min="1" value={rule.response_minutes} onChange={(e) => setSla((items) => items.map((item) => item.priority === rule.priority ? { ...item, response_minutes: Number(e.target.value) } : item))} /></label>
          <label className="field-label">Решение, мин<input type="number" min="1" value={rule.resolution_minutes} onChange={(e) => setSla((items) => items.map((item) => item.priority === rule.priority ? { ...item, resolution_minutes: Number(e.target.value) } : item))} /></label>
          <button className="button secondary" disabled={busy} onClick={() => saveSla(rule)}>Сохранить</button>
        </div>)}
      </div>
      <div className="form-footer"><span>Минуты учитываются только в рабочем календаре.</span></div>
    </section>

    <section className="surface-card form-card">
      <div className="section-heading"><div><span className="eyebrow muted">Распределение обращений</span><h2><Gauge size={19} /> Матрица компетенций</h2></div></div>
      <form className="competency-form" onSubmit={saveCompetency}>
        <label className="field-label">Специалист<select required value={competency.user_id} onChange={(e) => setCompetency({ ...competency, user_id: e.target.value })}>{specialists.map((person) => <option key={person.id} value={person.id}>{person.name}</option>)}</select></label>
        <label className="field-label">Категория<select required value={competency.category_id} onChange={(e) => setCompetency({ ...competency, category_id: e.target.value })}>{categories.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
        <label className="field-label">Уровень (0–10)<input type="number" min="0" max="10" step="0.1" value={competency.score} onChange={(e) => setCompetency({ ...competency, score: Number(e.target.value) })} /></label>
        <button className="button primary" disabled={busy || !competency.user_id || !competency.category_id}>Сохранить</button>
      </form>
      {competencies.length > 0 && <div className="competency-list">{competencies.map((item) => <div key={item.user_id + item.category_id}><b>{item.user_name}</b><span>{item.category_name}</span><strong>{item.score.toFixed(1)} / 10</strong></div>)}</div>}
      {specialists.length === 0 && <p className="muted-cell">Сначала создайте пользователя с ролью «Специалист».</p>}
    </section>

    <section className="surface-card form-card">
      <div className="section-heading"><div><span className="eyebrow muted">Доступ</span><h2><Users size={19} /> Пользователи</h2></div><span className="count-chip">{users.length}</span></div>
      <form className="user-create-form" onSubmit={addUser}>
        <label className="field-label">Имя<input required value={newUser.name} onChange={(e) => setNewUser({ ...newUser, name: e.target.value })} /></label>
        <label className="field-label">Email<input type="email" required value={newUser.email} onChange={(e) => setNewUser({ ...newUser, email: e.target.value })} /></label>
        <label className="field-label">Временный пароль<input type="password" minLength={10} required value={newUser.password} onChange={(e) => setNewUser({ ...newUser, password: e.target.value })} /></label>
        <label className="field-label">Роль<select value={newUser.roles} onChange={(e) => setNewUser({ ...newUser, roles: e.target.value })}><option value="employee">Сотрудник</option><option value="specialist">Специалист</option><option value="coordinator">Руководитель</option><option value="admin">Администратор</option></select></label>
        <button className="button primary" disabled={busy}><Plus size={15} /> Добавить</button>
      </form>
      <div className="user-list">{users.map((person) => <div className="user-row" key={person.id}>
        <div className="user-avatar">{person.name.slice(0, 1).toUpperCase()}</div>
        <div><b>{person.name}</b><span>{person.email}</span></div>
        <label className="user-role-editor"><span>Роли</span><select multiple size={2} value={person.roles.map((role) => role.code)} onChange={(e) => updateUser(person, { roles: Array.from(e.target.selectedOptions).map((option) => option.value) })}>
          <option value="employee">Сотрудник</option><option value="specialist">Специалист</option><option value="coordinator">Руководитель</option><option value="admin">Администратор</option>
        </select></label>
        <span className={"user-active " + (!person.is_active ? "inactive" : "")}><i /> {person.is_active ? "Активен" : "Отключен"}</span>
        <button className="button secondary user-toggle" disabled={busy} onClick={() => updateUser(person, { is_active: !person.is_active })}>{person.is_active ? "Отключить" : "Включить"}</button>
      </div>)}</div>
    </section>
  </div>;
}
function App() {
  const [token, setTokenState] = useState(localStorage.getItem("smem_token") || "");
  const [user, setUser] = useState<User | null>(null); const [view, setView] = useState("dashboard");
  const [tickets, setTickets] = useState<TicketItem[]>([]); const [categories, setCategories] = useState<Category[]>([]);
  const [summary, setSummary] = useState<Summary | null>(null); const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [selectedId, setSelectedId] = useState(""); const [detail, setDetail] = useState<TicketDetail | null>(null);
  const [loading, setLoading] = useState(false); const [error, setError] = useState("");
  const [notificationsOpen, setNotificationsOpen] = useState(false); const [sidebarOpen, setSidebarOpen] = useState(false);
  const [notificationToast, setNotificationToast] = useState<NotificationItem | null>(null);
  const [desktopPermission, setDesktopPermission] = useState(() =>
    typeof Notification !== "undefined" ? Notification.permission : "unsupported"
  );
  const knownNotificationIds = useRef<Set<string> | null>(null);

  function syncNotifications(items: NotificationItem[]) {
    const currentIds = new Set(items.map((item) => item.id));
    const previousIds = knownNotificationIds.current;
    knownNotificationIds.current = new Set([...(previousIds || []), ...currentIds].slice(-500));
    setNotifications(items);
    if (!previousIds) return;

    const incoming = items.filter((item) => !previousIds.has(item.id));
    if (incoming.length === 0) return;
    const latest = incoming[0];
    setNotificationToast(latest);

    if ((document.hidden || !document.hasFocus()) && typeof Notification !== "undefined" && Notification.permission === "granted") {
      incoming.slice(0, 5).forEach((item) => {
        const desktop = new Notification(item.title, { body: item.message, tag: item.id });
        desktop.onclick = () => {
          window.focus();
          if (item.ticket_id) void markRead(item);
          desktop.close();
        };
      });
    }
  }

  useEffect(() => {
    if (!notificationToast) return;
    const timer = window.setTimeout(() => setNotificationToast(null), 7000);
    return () => window.clearTimeout(timer);
  }, [notificationToast?.id]);

  async function refreshAll() {
    setLoading(true);
    try {
      const [ticketData, categoryData, reportData, notificationData] = await Promise.all([
        api<TicketItem[]>("/tickets"), api<Category[]>("/catalog/categories"),
        api<Summary>("/reports/summary"), api<NotificationItem[]>("/notifications")
      ]);
      setTickets(ticketData); setCategories(categoryData); setSummary(reportData); syncNotifications(notificationData); setError("");
    } catch (e) { setError(e instanceof Error ? e.message : "Не удалось загрузить данные"); }
    finally { setLoading(false); }
  }
  async function openTicket(id: string) {
    if (!id) { setView("tickets"); return; }
    setSelectedId(id); setView("ticket-detail");
    try { setDetail(await api<TicketDetail>("/tickets/" + id)); }
    catch (e) { setError(e instanceof Error ? e.message : "Не удалось открыть заявку"); }
  }
  async function reloadDetail() {
    if (selectedId) setDetail(await api<TicketDetail>("/tickets/" + selectedId));
    await refreshAll();
  }
  useEffect(() => {
    if (!token) { setUser(null); return; }
    api<User>("/auth/me").then(setUser).catch(() => { setToken(""); setTokenState(""); setUser(null); });
  }, [token]);
  useEffect(() => { if (user) refreshAll(); }, [user]);
  useEffect(() => {
    if (!user || !token) return;
    let active = true;
    let inFlight = false;
    const poll = async () => {
      if (inFlight) return;
      inFlight = true;
      try {
        const latest = await api<NotificationItem[]>("/notifications");
        if (active) syncNotifications(latest);
      } catch {
        // Notification polling is best-effort; do not interrupt the current screen.
      } finally {
        inFlight = false;
      }
    };
    void poll();
    const interval = window.setInterval(poll, 3000);
    const onVisibilityChange = () => { if (!document.hidden) void poll(); };
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      active = false;
      window.clearInterval(interval);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [user?.id, token]);
  useEffect(() => {
    if (!selectedId || !detail || view !== "ticket-detail") return;
    const pending = detail.status === "NEW" && detail.messages?.length === 1
      && detail.messages[0]?.author_type === "SYSTEM"
      && String(detail.messages[0]?.content || "").includes("AI определяет категорию");
    let attempts = 0;
    const interval = window.setInterval(async () => {
      attempts += 1;
      try {
        const updated = await api<TicketDetail>("/tickets/" + selectedId);
        const changed = updated.version !== detail.version
          || updated.status !== detail.status
          || updated.messages?.length !== detail.messages?.length;
        if (changed) {
          setDetail(updated);
          setTickets(await api<TicketItem[]>("/tickets"));
        }
      } catch {
        // Keep polling while the server is processing the ticket.
      }
      if (pending && attempts >= 480) window.clearInterval(interval);
    }, pending ? 1500 : 4000);
    return () => window.clearInterval(interval);
  }, [selectedId, view, detail?.status, detail?.messages?.length]);
  function handleLogin(newToken: string, person: User) { setTokenState(newToken); setUser(person); }
  function logout() { setToken(""); setTokenState(""); setUser(null); setDetail(null); setView("dashboard"); }
  async function createTicket(data: FormData) {
    const created = await api<TicketItem>("/tickets", { method: "POST", body: data, headers: { "Idempotency-Key": Date.now().toString(36) + "-" + Math.random().toString(36).slice(2) } });
    await refreshAll(); await openTicket(created.id);
  }
  async function updateStatus(body: any) { await api("/tickets/" + selectedId + "/status", { method: "PATCH", body: jsonBody(body) }); await reloadDetail(); }
  async function sendFeedback(body: any) { await api("/tickets/" + selectedId + "/feedback", { method: "POST", body: jsonBody(body) }); await reloadDetail(); }
  async function sendMessage(content: string) { await api("/tickets/" + selectedId + "/messages", { method: "POST", body: jsonBody({ content }) }); await reloadDetail(); }
  async function markRead(item: NotificationItem) {
    await api("/notifications/" + item.id + "/read", { method: "PATCH" });
    setNotifications((old) => old.map((n) => n.id === item.id ? { ...n, is_read: true } : n));
    setNotificationsOpen(false);
    if (item.ticket_id) openTicket(item.ticket_id);
  }
  async function enableDesktopNotifications() {
    if (typeof Notification === "undefined") return;
    try {
      const permission = await Notification.requestPermission();
      setDesktopPermission(permission);
    } catch { /* Browser permission may be unavailable. */ }
  }

  if (!token || !user) return <Login onLogin={handleLogin} />;
  const roles = rolesOf(user); const canSeeReports = isManager(user); const canEditKnowledge = roles.has("specialist") || isManager(user);
  const unread = notifications.filter((n) => !n.is_read).length;
  const nav = [
    { id: "dashboard", label: "Обзор", icon: LayoutDashboard },
    { id: "tickets", label: "Заявки", icon: Ticket },
    { id: "knowledge", label: "База знаний", icon: BookOpen },
    ...(canSeeReports ? [{ id: "reports", label: "Аналитика", icon: Activity }] : []),
    ...(roles.has("admin") ? [{ id: "admin", label: "Администрирование", icon: Settings2 }] : [])
  ];
  return <div className="app-shell">
    <aside className={"sidebar " + (sidebarOpen ? "sidebar-open" : "")}>
      <div className="sidebar-brand"><span className="brand-mark"><Headphones size={21} /></span><span>SMEM <b>TICKETS</b></span><button className="mobile-close" onClick={() => setSidebarOpen(false)}><X size={18} /></button></div>
      <div className="workspace-label">РАБОЧЕЕ ПРОСТРАНСТВО</div>
      <nav className="main-nav">{nav.map((item) => <button key={item.id} className={view === item.id ? "active" : ""} onClick={() => { setView(item.id); setSelectedId(""); setDetail(null); setSidebarOpen(false); }}><item.icon size={18} /><span>{item.label}</span>{item.id === "tickets" && <small>{tickets.length}</small>}</button>)}</nav>
      <div className="sidebar-bottom"><div className="sidebar-help"><div><LifeBuoy size={17} /></div><b>Нужна помощь?</b><span>Создайте заявку, и мы поможем разобраться.</span><button onClick={() => { setView("new-ticket"); setSidebarOpen(false); }}>Создать обращение <ArrowUpRight size={13} /></button></div>
        <div className="sidebar-user"><div className="user-avatar">{user.name.slice(0, 1).toUpperCase()}</div><div className="sidebar-user-text"><b>{user.name}</b><span>{user.roles.map((r) => r.name).join(" · ")}</span></div><button className="icon-button dark" title="Выйти" onClick={logout}><LogOut size={16} /></button></div>
      </div>
    </aside>
    {sidebarOpen && <div className="mobile-scrim" onClick={() => setSidebarOpen(false)} />}
    <main className="main-area">
      <header className="topbar"><div className="topbar-left"><button className="mobile-menu" onClick={() => setSidebarOpen(true)}>☰</button><div className="breadcrumbs">Строймет <span>/</span> <b>{nav.find((n) => n.id === view)?.label || (view === "new-ticket" ? "Новая заявка" : view === "ticket-detail" ? "Карточка заявки" : "Рабочая область")}</b></div></div>
        <div className="topbar-right"><span className="system-state"><i /> Система активна</span><div className="notification-wrap"><button className="icon-button notification-button" onClick={() => setNotificationsOpen(!notificationsOpen)}><Bell size={18} />{unread > 0 && <i>{unread > 9 ? "9+" : unread}</i>}</button>
          {notificationsOpen && <div className="notification-popover"><div className="popover-head"><b>Уведомления</b><button onClick={() => setNotificationsOpen(false)}><X size={15} /></button></div>
            {desktopPermission === "default" && <button className="text-button" style={{ padding: "8px 0", fontSize: 10 }} onClick={enableDesktopNotifications}>Включить уведомления рабочего стола</button>}
            {desktopPermission === "denied" && <small style={{ display: "block", padding: "6px 0", color: "#929eac", fontSize: 9 }}>Браузер заблокировал системные уведомления. Разрешите их в настройках сайта.</small>}
            {notifications.length ? notifications.slice(0, 8).map((item) => <button key={item.id} className={"notification-item " + (!item.is_read ? "unread" : "")} onClick={() => markRead(item)}><b>{item.title}</b><span>{item.message}</span><small>{formatDate(item.created_at)}</small></button>) : <div className="popover-empty">Новых уведомлений нет</div>}</div>}
        </div><div className="topbar-avatar" title={user.name}>{user.name.slice(0, 1).toUpperCase()}</div></div>
      </header>
      {notificationToast && <div
        role="button"
        tabIndex={0}
        onClick={() => { const item = notificationToast; setNotificationToast(null); void markRead(item); }}
        onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); const item = notificationToast; setNotificationToast(null); void markRead(item); } }}
        style={{ position: "fixed", right: 24, bottom: 24, zIndex: 50, width: "min(360px, calc(100vw - 32px))", display: "flex", alignItems: "flex-start", gap: 12, padding: 16, background: "#ffffff", border: "1px solid #dfe6f0", borderRadius: 12, boxShadow: "0 12px 35px #17263a24", cursor: "pointer" }}
      >
        <span style={{ width: 34, height: 34, borderRadius: 9, background: "#edf3ff", color: "#356be8", display: "grid", placeItems: "center", flex: "none" }}><Bell size={17} /></span>
        <span style={{ display: "grid", gap: 4, minWidth: 0, flex: 1 }}>
          <b style={{ fontSize: 12, color: "#26364b" }}>{notificationToast.title}</b>
          <span style={{ fontSize: 11, color: "#718197", lineHeight: 1.5 }}>{notificationToast.message}</span>
          <small style={{ fontSize: 9, color: "#9aa5b2" }}>Нажмите, чтобы открыть заявку</small>
        </span>
        <button aria-label="Закрыть уведомление" onClick={(event) => { event.stopPropagation(); setNotificationToast(null); }} style={{ border: 0, background: "transparent", color: "#8b97a7", cursor: "pointer", padding: 0 }}><X size={15} /></button>
      </div>}
      <div className="content-area">
        {error && <div className="error-box global-error"><AlertCircle size={16} />{error}<button onClick={() => setError("")}><X size={14} /></button></div>}
        {loading && <div className="loading-line" />}
        {view === "dashboard" && <Dashboard summary={summary} tickets={tickets} onOpen={openTicket} onCreate={() => setView("new-ticket")} />}
        {view === "tickets" && <TicketList tickets={tickets} onOpen={openTicket} />}
        {view === "new-ticket" && <NewTicket onCancel={() => setView("dashboard")} onSubmit={createTicket} />}
        {view === "ticket-detail" && detail && <TicketDetailView ticket={detail} currentUser={user} onBack={() => setView("tickets")} onRefresh={reloadDetail} onStatus={updateStatus} onFeedback={sendFeedback} onSend={sendMessage} />}
        {view === "ticket-detail" && !detail && <EmptyState title="Заявка загружается" text="Обновите страницу, если карточка не открылась." />}
        {view === "knowledge" && <KnowledgePage canEdit={canEditKnowledge} canPublish={roles.has("admin")} currentUserId={user.id} />}
        {view === "reports" && canSeeReports && <ReportsPage summary={summary} />}
        {view === "admin" && roles.has("admin") && <AdminPage />}
      </div>
      <footer className="app-footer"><span>SMEM Tickets <b>v1.0</b></span><span>Система учета обращений · ГК «Строймет»</span><span><ShieldCheck size={13} /> Защищённое соединение</span></footer>
    </main>
  </div>;
}

export default App;
