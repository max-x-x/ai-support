import { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  Check,
  CheckCheck,
  ChevronRight,
  Clock3,
  Headphones,
  LayoutDashboard,
  LogOut,
  MessagesSquare,
  Monitor,
  PanelRightClose,
  Search,
  ShieldCheck,
  Users,
  Package,
  BookOpen,
  Database,
  Plug,
  BarChart3,
  Settings2,
  ClipboardCheck,
  FileText,
  Calculator,
} from "lucide-react";
import { api, ApiError, shortTime } from "../api";
import type { StaffSession, Conversation, Overview } from "../api";
import { Logo, ErrorNote, Avatar, Status } from "../components/ui";
import { History, Composer } from "../components/chat";
import { useEvents } from "../hooks/useEvents";
import { DataWorkspace } from "./DataWorkspace";
import { AgentPanel } from "./AgentPanel";
import { Integrations } from "./Integrations";
import { Metrics } from "./Metrics";
import { AgentSettings } from "./AgentSettings";
import { ConversationContext } from "../components/ConversationContext";
import { DocumentsPanel } from "../components/DocumentsPanel";
import { KnowledgeReview } from "./KnowledgeReview";
import { Economics } from "./Economics";
import { OutcomeControls } from "../components/OutcomeControls";
import { DeliveryFailures } from "../components/DeliveryFailures";
import { useConversationQueue } from "../hooks/useConversationQueue";

export function Workspace({
  session,
  onLogout,
}: {
  session: StaffSession;
  onLogout: () => void;
}) {
  const [selected, setSelected] = useState<string | null>(null),
    [conversation, setConversation] = useState<Conversation | null>(null),
    [filter, setFilter] = useState("waiting"),
    [search, setSearch] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [documentsOpen, setDocumentsOpen] = useState(false),
    [tab, setTab] = useState(() =>
      [
        "inbox",
        "overview",
        "team",
        "catalog",
        "knowledge",
        "imports",
        "agent",
        "integrations",
        "metrics",
        "settings",
        "review",
        "economics",
      ].includes(location.hash.slice(1))
        ? location.hash.slice(1)
        : "inbox",
    ),
    [overview, setOverview] = useState<Overview | null>(null),
    [users, setUsers] = useState<
      { id: string; display_name: string; email: string; role: string }[]
    >([]),
    [details, setDetails] = useState(
      () => window.matchMedia("(min-width:1450px)").matches,
    );
  const selection = useRef(selected);
  useEffect(() => {
    history.replaceState(null, "", "#" + tab);
  }, [tab]);
  selection.current = selected;
  function handleError(e: unknown) {
    if (e instanceof ApiError && e.status === 401) {
      onLogout();
      return;
    }
    setError((e as Error).message);
  }
  const queue = useConversationQueue(filter, search, handleError);
  const items = queue.items;
  async function refresh() {
    try {
      const [, stats] = await Promise.all([
        queue.reload(),
        api<Overview>("/staff/overview"),
      ]);
      setOverview(stats);
      const id = selection.current;
      if (id) {
        const c = await api<Conversation>(`/staff/conversations/${id}`);
        if (selection.current === id)
          setConversation((old) =>
            !old || old.id !== id || old.revision <= c.revision ? c : old,
          );
      }
    } catch (e) {
      handleError(e);
    }
  }
  useEffect(() => {
    void refresh();
  }, []);
  useEffect(() => {
    setConversation(null);
    if (selected)
      void api<Conversation>(`/staff/conversations/${selected}`)
        .then((c) => {
          if (selection.current === c.id) setConversation(c);
        })
        .catch(handleError);
  }, [selected]);
  useEffect(() => {
    if (tab === "team")
      void api<typeof users>("/staff/users").then(setUsers).catch(handleError);
  }, [tab]);
  const connected = useEvents(
    "staff",
    session.cursor,
    () => void refresh(),
    onLogout,
  );
  const mine =
    conversation?.owner_id === session.user.id &&
    conversation.status === "manager_active";
  async function action(kind: "claim" | "release" | "close" | "return_to_bot") {
    if (!conversation || busy) return;
    setBusy(true);
    setError("");
    try {
      await api(
        `/staff/conversations/${conversation.id}/${kind}`,
        { expected_epoch: conversation.owner_epoch },
        session.csrf,
      );
      setFilter(
        kind === "claim"
          ? "mine"
          : kind === "close"
            ? "closed"
            : kind === "return_to_bot"
              ? "bot"
              : "waiting",
      );
      await refresh();
    } catch (e) {
      handleError(e);
      await refresh();
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="workspace">
      <aside className="sidebar">
        <a href="/" className="sidebar-logo">
          <Logo />
        </a>
        <div className="workspace-label">SUPPORT WORKSPACE</div>
        <nav aria-label="Разделы кабинета">
          <button
            className={tab === "agent" ? "active" : ""}
            onClick={() => setTab("agent")}
          >
            <ShieldCheck size={20} />
            ИИ-агент
          </button>
          <button
            className={tab === "overview" ? "active" : ""}
            onClick={() => setTab("overview")}
          >
            <LayoutDashboard size={20} />
            Обзор
          </button>
          <button
            className={tab === "inbox" ? "active" : ""}
            onClick={() => setTab("inbox")}
          >
            <MessagesSquare size={20} />
            Диалоги
            {overview?.waiting ? (
              <span className="nav-count">{overview.waiting}</span>
            ) : null}
          </button>
          <button
            className={tab === "catalog" ? "active" : ""}
            onClick={() => setTab("catalog")}
          >
            <Package size={20} />
            Каталог
          </button>
          <button
            className={tab === "knowledge" ? "active" : ""}
            onClick={() => setTab("knowledge")}
          >
            <BookOpen size={20} />
            База знаний
          </button>
          <button
            className={tab === "imports" ? "active" : ""}
            onClick={() => setTab("imports")}
          >
            <Database size={20} />
            Импорты
          </button>
          <button
            className={tab === "metrics" ? "active" : ""}
            onClick={() => setTab("metrics")}
          >
            <BarChart3 size={20} />
            Метрики
          </button>
          <button
            className={tab === "integrations" ? "active" : ""}
            onClick={() => setTab("integrations")}
          >
            <Plug size={20} />
            Интеграции
          </button>
          <button
            className={tab === "economics" ? "active" : ""}
            onClick={() => setTab("economics")}
          >
            <Calculator size={20} />
            Экономика
          </button>
          <button
            className={tab === "settings" ? "active" : ""}
            onClick={() => setTab("settings")}
          >
            <Settings2 size={20} />
            Настройки
          </button>
          <button
            className={tab === "review" ? "active" : ""}
            onClick={() => setTab("review")}
          >
            <ClipboardCheck size={20} />
            Одобрение знаний
          </button>
          {session.user.role === "admin" && (
            <button
              className={tab === "team" ? "active" : ""}
              onClick={() => setTab("team")}
            >
              <Users size={20} />
              Команда
            </button>
          )}
        </nav>
        <div className="sidebar-note">
          <Headphones size={22} />
          <strong>Личная поддержка</strong>
          <p>
            Внимание к деталям.
            <br />
            Помощь в каждом диалоге.
          </p>
        </div>
        <a href="/" target="_blank" rel="noreferrer" className="demo-link">
          <Monitor size={17} /> Открыть демосайт <ArrowUpRight size={15} />
        </a>
        <div className="staff-profile">
          <Avatar name={session.user.display_name} small />
          <div>
            <strong>{session.user.display_name.split(" ·")[0]}</strong>
            <span>
              {session.user.role === "admin" ? "Администратор" : "Менеджер"}
            </span>
          </div>
          <button
            className="icon-button"
            aria-label="Выйти"
            onClick={() =>
              void api("/staff/logout", {}, session.csrf)
                .then(onLogout)
                .catch(handleError)
            }
          >
            <LogOut size={17} />
          </button>
        </div>
      </aside>
      <main className="workspace-main">
        <header className="workspace-header">
          <div>
            <span className="header-crumb">
              Рабочее пространство <ChevronRight size={12} />{" "}
              {
                {
                  inbox: "Диалоги",
                  team: "Команда",
                  overview: "Обзор",
                  catalog: "Каталог",
                  knowledge: "База знаний",
                  imports: "Импорты",
                  agent: "ИИ-агент",
                  integrations: "Интеграции",
                  metrics: "Метрики",
                  settings: "Настройки",
                  review: "Одобрение знаний",
                  economics: "Экономика",
                }[tab]
              }
            </span>
            <h1>
              {
                {
                  inbox: "Центр поддержки",
                  team: "Ваша команда",
                  overview: "Всё под контролем",
                  catalog: "Продукты и лицензии",
                  knowledge: "Проверенные знания",
                  imports: "Управление данными",
                  agent: "Управление ИИ-агентом",
                  integrations: "Чат на ваших сайтах",
                  metrics: "Показатели поддержки",
                  settings: "Настройки агента",
                  review: "Новые знания команды",
                  economics: "Стоимость и допущения",
                }[tab]
              }
            </h1>
          </div>
          <div className={`connection ${connected ? "online" : ""}`}>
            <i />
            {connected
              ? "Обновления в реальном времени"
              : "Восстанавливаем соединение"}
          </div>
        </header>
        <ErrorNote message={error} />
        {tab === "economics" ? (
          <Economics session={session} />
        ) : tab === "review" ? (
          <KnowledgeReview session={session} />
        ) : tab === "integrations" ? (
          <Integrations session={session} />
        ) : tab === "metrics" ? (
          <Metrics />
        ) : tab === "settings" ? (
          <AgentSettings session={session} />
        ) : tab === "agent" ? (
          <AgentPanel session={session} />
        ) : tab === "catalog" || tab === "knowledge" || tab === "imports" ? (
          <DataWorkspace key={tab} mode={tab} session={session} />
        ) : tab === "overview" ? (
          <section className="overview">
            <div className="overview-heading">
              <div>
                <span className="eyebrow">СЕГОДНЯ В РАБОЧЕМ ПРОСТРАНСТВЕ</span>
                <h2>Каждый диалог имеет значение</h2>
              </div>
              <button
                className="button primary"
                onClick={() => setTab("inbox")}
              >
                К обращениям <ArrowRight size={17} />
              </button>
            </div>
            <div className="metric-grid">
              {[
                ["Ожидают ответа", overview?.waiting, Clock3],
                ["В работе", overview?.active, MessagesSquare],
                ["Завершены", overview?.closed, CheckCheck],
                [
                  "Клиент подтвердил решение",
                  overview?.customer_resolved,
                  CheckCheck,
                ],
              ].map(([label, value, Icon]) => {
                const Component = Icon as typeof Clock3;
                return (
                  <div className="metric" key={String(label)}>
                    <Component size={24} />
                    <strong>{String(value ?? "—")}</strong>
                    <span>{String(label)}</span>
                  </div>
                );
              })}
            </div>
            <div className="delivery-panel">
              <ShieldCheck size={25} />
              <div>
                <h3>
                  {overview?.worker_healthy && !overview.failed
                    ? "Доставка сообщений работает"
                    : "Проверьте доставку сообщений"}
                </h3>
                <p>
                  В очереди: {overview?.pending ?? "—"} · С ошибкой:{" "}
                  {overview?.failed ?? "—"}. Режим ИИ доступен в разделе
                  «ИИ-агент».
                </p>
              </div>
            </div>
            <DeliveryFailures
              session={session}
              onRecovered={() => void refresh()}
            />
            <div className="delivery-panel">
              <ShieldCheck size={25} />
              <div>
                <h3>Данные и расходы</h3>
                <p>
                  Источников с ошибкой последнего обновления:{" "}
                  {overview?.failed_updates ?? "—"}. Вызовов Polza с
                  неподтверждённой стоимостью: {overview?.unknown_costs ?? "—"}.
                </p>
                <button
                  className="text-button"
                  onClick={() => setTab("imports")}
                >
                  Открыть обновления
                </button>
                <button
                  className="text-button"
                  onClick={() => setTab("metrics")}
                >
                  Открыть измерения
                </button>
              </div>
            </div>
          </section>
        ) : tab === "team" ? (
          <section className="team-section">
            <h2>Доступ к рабочему пространству</h2>
            <p>
              Менеджеры работают с обращениями. Администратору также доступен
              состав команды.
            </p>
            <div className="team-list">
              {users.map((u) => (
                <div key={u.id}>
                  <Avatar name={u.display_name} />
                  <span>
                    <strong>{u.display_name}</strong>
                    <small>{u.email}</small>
                  </span>
                  <span className="team-role">
                    {u.role === "admin" ? "Администратор" : "Менеджер"}
                  </span>
                </div>
              ))}
            </div>
          </section>
        ) : (
          <div
            className={`inbox ${selected ? "has-selection" : ""} ${details ? "show-details" : "hide-details"}`}
          >
            <section className="queue">
              <div className="queue-title">
                <h2>Входящие</h2>
                <span>{items.length}</span>
                <MessagesSquare size={19} />
              </div>
              <label className="search-field">
                <Search size={17} />
                <input
                  aria-label="Поиск диалогов"
                  placeholder="Поиск по диалогам"
                  maxLength={200}
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              </label>
              <div className="queue-filters">
                {[
                  ["waiting", "Ожидают"],
                  ["mine", "Мои"],
                  ["bot", "У ИИ"],
                  ["all", "Все"],
                  ["closed", "Завершены"],
                ].map(([key, label]) => (
                  <button
                    className={filter === key ? "active" : ""}
                    key={key}
                    onClick={() => setFilter(key)}
                  >
                    {label}
                    {key === "waiting" && overview?.waiting
                      ? ` ${overview.waiting}`
                      : ""}
                  </button>
                ))}
              </div>
              <div className="queue-items">
                {items.length ? (
                  items.map((c) => (
                    <button
                      key={c.id}
                      className={`queue-item ${selected === c.id ? "selected" : ""}`}
                      onClick={() => {
                        setSelected(c.id);
                        setError("");
                      }}
                    >
                      <div className="queue-item-head">
                        <Avatar name={c.customer_name} small />
                        <strong>{c.customer_name}</strong>
                        <time>{shortTime(c.updated_at)}</time>
                      </div>
                      <h3>{c.subject}</h3>
                      <p>{c.last_message}</p>
                      <div className="queue-item-foot">
                        <Status conversation={c} />
                        <span>Веб-чат</span>
                      </div>
                    </button>
                  ))
                ) : (
                  <div className="queue-empty">
                    <CheckCheck size={30} />
                    <strong>
                      {queue.loading
                        ? "Загружаем обращения…"
                        : search
                          ? "Ничего не найдено"
                          : "Здесь пока спокойно"}
                    </strong>
                    <p>
                      {search
                        ? "Попробуйте другой запрос."
                        : "Новые обращения появятся здесь."}
                    </p>
                  </div>
                )}
              </div>
              <nav className="queue-pagination" aria-label="Страницы диалогов">
                <button
                  className="text-button"
                  disabled={!queue.hasPrevious || queue.loading}
                  onClick={queue.previous}
                >
                  Назад
                </button>
                <span>Страница {queue.pageNumber}</span>
                <button
                  className="text-button"
                  disabled={!queue.hasNext || queue.loading}
                  onClick={queue.next}
                >
                  Далее
                </button>
                <button
                  className="text-button"
                  disabled={queue.loading}
                  onClick={() => {
                    queue.first();
                    void refresh();
                  }}
                >
                  В начало
                </button>
              </nav>
              <div className="queue-bottom">
                <ShieldCheck size={13} /> История сохраняется автоматически
              </div>
            </section>
            <section className="conversation-panel">
              {!conversation ? (
                <div className="empty-conversation">
                  <span>
                    <MessagesSquare size={39} />
                  </span>
                  <h2>
                    {selected ? "Открываем диалог…" : "Начните с диалога"}
                  </h2>
                  <p>
                    Выберите обращение слева, чтобы увидеть историю и помочь
                    клиенту.
                  </p>
                  <a href="/" target="_blank" rel="noreferrer">
                    Открыть клиентский чат <ArrowUpRight size={16} />
                  </a>
                </div>
              ) : (
                <>
                  <header className="conversation-header">
                    <button
                      className="icon-button mobile-back"
                      aria-label="К списку диалогов"
                      onClick={() => setSelected(null)}
                    >
                      <ArrowLeft size={20} />
                    </button>
                    <Avatar name={conversation.customer_name} />
                    <div>
                      <h2>{conversation.customer_name}</h2>
                      <span>Веб-чат · {conversation.site_name ?? "Store"}</span>
                    </div>
                    <button
                      className="icon-button"
                      aria-label="Документы диалога"
                      onClick={() => setDocumentsOpen(true)}
                    >
                      <FileText size={19} />
                    </button>
                    <button
                      className="icon-button"
                      aria-label="Показать или скрыть сведения"
                      onClick={() => setDetails(!details)}
                    >
                      <PanelRightClose size={19} />
                    </button>
                  </header>
                  <div className="ownership-bar">
                    <Status conversation={conversation} />
                    {conversation.status === "waiting_for_manager" ||
                    conversation.status === "bot_active" ? (
                      <button
                        className="button primary compact"
                        disabled={busy}
                        onClick={() => void action("claim")}
                      >
                        Принять диалог <ArrowRight size={14} />
                      </button>
                    ) : (
                      <span className="owner-label">
                        {mine
                          ? "Вы отвечаете клиенту"
                          : conversation.owner_name}
                      </span>
                    )}
                  </div>
                  <History conversation={conversation} side="staff" />
                  {documentsOpen && (
                    <DocumentsPanel
                      key={`documents-${conversation.id}`}
                      conversation={conversation}
                      staff
                      csrf={session.csrf}
                      canCreate={mine}
                      onClose={() => setDocumentsOpen(false)}
                    />
                  )}
                  {mine && (
                    <div className="conversation-actions">
                      {conversation.agent_available && (
                        <button
                          disabled={busy}
                          onClick={() => void action("return_to_bot")}
                        >
                          Вернуть ИИ
                        </button>
                      )}
                      <button
                        disabled={busy}
                        onClick={() => void action("release")}
                      >
                        Вернуть в очередь
                      </button>
                      <button
                        disabled={busy}
                        onClick={() => void action("close")}
                      >
                        <Check size={14} /> Завершить диалог
                      </button>
                    </div>
                  )}
                  {mine && (
                    <OutcomeControls
                      conversation={conversation}
                      csrf={session.csrf}
                      staff
                      onUpdate={() => void refresh()}
                    />
                  )}
                  <Composer
                    key={conversation.id}
                    disabled={!mine}
                    placeholder={
                      mine
                        ? "Напишите ответ клиенту…"
                        : conversation.status === "waiting_for_manager"
                          ? "Примите диалог, чтобы ответить"
                          : conversation.status === "closed"
                            ? "Диалог завершён"
                            : conversation.status === "bot_active"
                              ? "Отвечает ИИ. Примите диалог, чтобы подключиться."
                              : "Отвечает другой менеджер"
                    }
                    onSend={async (text, id) => {
                      await api(
                        `/staff/conversations/${conversation.id}/messages`,
                        {
                          text,
                          external_id: id,
                          expected_epoch: conversation.owner_epoch,
                        },
                        session.csrf,
                      );
                      await refresh();
                    }}
                  />
                </>
              )}
            </section>
            {details && (
              <>
                <button
                  className="context-backdrop"
                  tabIndex={-1}
                  aria-label="Закрыть контекст диалога"
                  onClick={() => setDetails(false)}
                />
                <ConversationContext
                  conversation={conversation}
                  onClose={() => setDetails(false)}
                />
              </>
            )}
          </div>
        )}
      </main>
    </div>
  );
}
