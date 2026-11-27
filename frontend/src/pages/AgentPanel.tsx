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
  permit: {
    id: string;
    closed: boolean;
    expires_at: string;
    cap_rub: string;
    requests: number;
    max_requests: number;
    confirmed_cost_rub: string;
    unknown_or_active_reserve_rub: string;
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
                      new Date(data.permit.expires_at).getTime() < Date.now()))
                }
                onClick={() => void toggle()}
              >
                <Power size={16} />
                {data.control.enabled ? "Остановить ИИ" : "Включить ИИ"}
              </button>
            )}
          </div>
          <div className="agent-budget">
            <h3>Расходы текущей проверки</h3>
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
                    <dt>Запросы</dt>
                    <dd>
                      {data.permit.requests} / {data.permit.max_requests}
                    </dd>
                  </div>
                </dl>
                <p>
                  {data.permit.closed
                    ? "Разрешение закрыто. Повторное включение не сбрасывает расходы."
                    : `Разрешение действует до ${new Date(data.permit.expires_at).toLocaleString("ru-RU")}.`}
                </p>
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
