import { useEffect, useState } from "react";
import { Bot, ShieldCheck, Power } from "lucide-react";
import { api, type StaffSession } from "../api";
import { ErrorNote } from "../components/ui";
import { money } from "../components/AgentCards";
import "./agent.css";

type State = {
  control: { enabled: boolean; mode: string; revision: number };
  available: boolean;
  model: string;
  provider: string;
  reservation_rub: string;
  permit: {
    id: string;
    kind: "temporary" | "daily";
    closed: boolean;
    expires_at: string;
    cap_rub: string;
    requests: number;
    max_requests: number;
    confirmed_cost_rub: string;
    unknown_or_active_reserve_rub: string;
    remaining_rub: string;
    resets_at: string;
  } | null;
  turns: {
    id: string;
    status: string;
    tool_count: number;
    request_count: number;
    error_code: string | null;
    started_at: string | null;
  }[];
};
const states: Record<string, string> = {
  queued: "Ожидает",
  running: "ИИ отвечает",
  completed: "Ответ сохранён",
  cancelled: "Остановлен",
  failed: "Передан менеджеру",
};
export function AgentPanel({ session }: { session: StaffSession }) {
  const [data, setData] = useState<State | null>(null),
    [error, setError] = useState(""),
    [budget, setBudget] = useState<string | null>(null),
    [budgetRevision, setBudgetRevision] = useState<number | null>(null),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);
  async function refresh() {
    try {
      setData(await api<State>("/staff/agent"));
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => {
    void refresh();
    const id = setInterval(() => void refresh(), 3000);
    return () => clearInterval(id);
  }, []);
  async function toggle() {
    if (!data) return;
    setBusy(true);
    setError("");
    try {
      await api(
        "/staff/agent/control",
        {
          enabled: !data.control.enabled,
          expected_revision: data.control.revision,
        },
        session.csrf,
      );
      await refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function saveBudget() {
    if (!data) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api(
        "/staff/agent/budget",
        {
          cap_rub: budget ?? data.permit?.cap_rub ?? "150",
          expected_revision: budgetRevision ?? data.control.revision,
        },
        session.csrf,
      );
      setBudget(null);
      setBudgetRevision(null);
      setNotice("Суточный лимит сохранён. Учтённые расходы не сброшены.");
      await refresh();
    } catch (e) {
      setError((e as Error).message);
      setBudget(null);
      setBudgetRevision(null);
      await refresh();
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="data-workspace agent-panel">
      <div className="data-intro">
        <div>
          <div className="eyebrow">КОНСУЛЬТАЦИЯ С ПОДДЕРЖКОЙ КОМАНДЫ</div>
          <h2>ИИ-агент Store</h2>
          <p>
            Подбор по каталогу, ответы по источникам и предварительный расчёт.
          </p>
        </div>
        <Bot size={34} />
      </div>
      <ErrorNote message={error} />
      {data && (
        <>
          <div className="agent-summary">
            <div>
              <span className={`agent-badge ${data.available ? "on" : ""}`}>
                {data.available
                  ? data.control.mode === "fixture"
                    ? "Проверочный сценарий · не модель"
                    : "Готов к диалогу"
                  : data.control.enabled
                    ? "Пауза · ИИ недоступен"
                    : "Выключен"}
              </span>
              <h3>{data.model}</h3>
              <p>{data.provider}</p>
              <span className="agent-rule">
                <ShieldCheck size={15} /> Скидка до 5% · расчёты и источники
                проверяет сервер
              </span>
            </div>
            {session.user.role === "admin" && (
              <button
                className="button primary"
                disabled={
                  busy ||
                  (!data.control.enabled &&
                    (!data.permit ||
                      data.permit.closed ||
                      (data.permit.kind !== "daily" &&
                        new Date(data.permit.expires_at).getTime() <
                          Date.now())))
                }
                onClick={() => void toggle()}
              >
                <Power size={16} />
                {data.control.enabled ? "Остановить ИИ" : "Включить ИИ"}
              </button>
            )}
          </div>
          <div className="agent-budget">
            <h3>
              {data.permit?.kind === "daily"
                ? "Суточный бюджет · Москва"
                : "Расходы текущей проверки"}
            </h3>
            {session.user.role === "admin" && data.control.mode === "polza" && (
              <form
                className="agent-budget-form"
                onSubmit={(event) => {
                  event.preventDefault();
                  void saveBudget();
                }}
              >
                <label htmlFor="daily-budget">
                  Лимит на сутки, ₽
                  <input
                    id="daily-budget"
                    type="number"
                    min="0.01"
                    max="10000"
                    step="0.01"
                    required
                    value={
                      budget ??
                      (data.permit
                        ? String(Number(data.permit.cap_rub))
                        : "150")
                    }
                    onChange={(event) => {
                      if (budget === null)
                        setBudgetRevision(data.control.revision);
                      setBudget(event.target.value);
                    }}
                  />
                </label>
                <button className="button primary" disabled={busy}>
                  Сохранить суточный лимит
                </button>
              </form>
            )}
            {notice && <p role="status">{notice}</p>}
            {data.permit ? (
              <>
                <dl>
                  <div>
                    <dt>Лимит</dt>
                    <dd>{money(data.permit.cap_rub, "RUB")}</dd>
                  </div>
                  <div>
                    <dt>Подтверждено провайдером</dt>
                    <dd>{money(data.permit.confirmed_cost_rub, "RUB")}</dd>
                  </div>
                  <div>
                    <dt>Активный / неопределённый резерв</dt>
                    <dd>
                      {money(data.permit.unknown_or_active_reserve_rub, "RUB")}
                    </dd>
                  </div>
                  <div>
                    <dt>
                      {data.permit.kind === "daily"
                        ? "Доступный остаток"
                        : "Запросы"}
                    </dt>
                    <dd>
                      {data.permit.kind === "daily"
                        ? money(data.permit.remaining_rub, "RUB")
                        : `${data.permit.requests} / ${data.permit.max_requests}`}
                    </dd>
                  </div>
                </dl>
                <p>
                  {data.permit.closed
                    ? "Разрешение закрыто. Повторное включение не сбрасывает расходы."
                    : data.permit.kind === "daily"
                      ? `Постоянный режим. Новые сутки: ${new Date(data.permit.resets_at).toLocaleString("ru-RU", { timeZone: "Europe/Moscow" })} МСК. Запросов с учётом незавершённых: ${data.permit.requests}.`
                      : `Разрешение действует до ${new Date(data.permit.expires_at).toLocaleString("ru-RU")}.`}
                </p>
                {data.permit.kind === "daily" && (
                  <p>
                    Перед каждым запросом резервируется{" "}
                    {money(data.reservation_rub, "RUB")}; затем учитывается
                    стоимость провайдера. Если остатка не хватает на резерв, ИИ
                    ждёт новых суток или изменения лимита. Неопределённые
                    списания сохраняют резерв между сутками. Выключенный вручную
                    ИИ сам не включается. Переданные менеджеру диалоги остаются
                    у команды.
                  </p>
                )}
              </>
            ) : (
              <p>
                Разрешение расходов ещё не открыто. Чат работает с менеджером.
              </p>
            )}
          </div>
          <h3 className="agent-history-title">Последние обращения к ИИ</h3>
          <div className="agent-runs">
            {data.turns.map((turn) => (
              <article key={turn.id}>
                <strong>{states[turn.status]}</strong>
                <span>
                  Инструменты: {turn.tool_count} · запросы модели:{" "}
                  {turn.request_count}
                </span>
                {turn.error_code && <small>Причина: {turn.error_code}</small>}
              </article>
            ))}
            {!data.turns.length && <p>Обращений пока нет.</p>}
          </div>
        </>
      )}
    </section>
  );
}
