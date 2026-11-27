import { useEffect, useState } from "react";
import { api, type StaffSession } from "../api";
import { ErrorNote } from "../components/ui";
type Assumptions = {
  conversations: number;
  months: number;
  hosting_monthly_rub: string | null;
  maintenance_monthly_rub: string | null;
  labor_hour_rub: string | null;
  manual_minutes: number;
  automation_share: string;
};
type Data = {
  configuration: { revision: number; settings: Assumptions };
  forecast: {
    sample_conversations: number;
    cost_per_conversation_rub: string | null;
    model_forecast_rub: string | null;
    fixed_forecast_rub: string | null;
    total_forecast_rub: string | null;
    manual_hours: string;
    assumed_freed_hours: string;
    assumed_labor_value_rub: string | null;
    net_value_rub: string | null;
  };
  samples: {
    conversation_id: string;
    label: string;
    customer_messages: number;
    requests: number;
    cost_rub: string | null;
    eligible: boolean;
    missing_cost: number;
    missing_usage: number;
    outcome: string | null;
  }[];
};
const value = (v: string | null, suffix = " ₽") =>
  v === null
    ? "Нет данных"
    : Number(v).toLocaleString("ru-RU", { maximumFractionDigits: 4 }) + suffix;
export function Economics({ session }: { session: StaffSession }) {
  const [data, setData] = useState<Data | null>(null),
    [draft, setDraft] = useState<Assumptions | null>(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  async function load() {
    setBusy(true);
    try {
      const d = await api<Data>("/staff/economics");
      setData(d);
      setDraft(d.configuration.settings);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    void load();
  }, []);
  async function save() {
    if (!data || !draft) return;
    setBusy(true);
    try {
      await api(
        "/staff/economics/settings",
        { settings: draft, expected_revision: data.configuration.revision },
        session.csrf,
      );
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="workspace-section">
      <div className="section-intro">
        <div>
          <span className="eyebrow">ИЗМЕРЕНИЯ И ПРОГНОЗ</span>
          <h2>Экономика решения</h2>
          <p>
            Базовый объём — 500 обращений за полгода. Пилотные диалоги
            синтетические; доля автоматизации задаётся как допущение.
          </p>
        </div>
        <button
          className="button secondary"
          disabled={busy}
          onClick={() => void load()}
        >
          Обновить
        </button>
      </div>
      <ErrorNote message={error} />
      {!data || !draft ? (
        <p>{error ? "Повторите загрузку." : "Собираем измерения…"}</p>
      ) : (
        <>
          <div className="stats-row">
            {[
              [
                "Обращений в пилоте",
                String(data.forecast.sample_conversations),
              ],
              [
                "Модель на обращение",
                value(data.forecast.cost_per_conversation_rub),
              ],
              ["Модель за период", value(data.forecast.model_forecast_rub)],
              [
                "Полные расходы за период",
                value(data.forecast.total_forecast_rub),
              ],
            ].map(([label, v]) => (
              <article key={label}>
                <span>{label}</span>
                <strong>{v}</strong>
              </article>
            ))}
          </div>
          <div className="metrics-columns">
            <form
              className="settings-card"
              onSubmit={(e) => {
                e.preventDefault();
                void save();
              }}
            >
              <h3>Допущения прогноза</h3>
              <p className="muted-copy">
                Пустая стоимость означает «не определена». Ноль — явное
                допущение об отсутствии этой статьи. Валюта: RUB, без пересчёта
                курса.
              </p>
              <fieldset
                disabled={busy || session.user.role !== "admin"}
                className="economic-inputs"
              >
                <legend className="sr-only">Параметры экономики</legend>
                {(
                  [
                    ["conversations", "Обращений за период"],
                    ["months", "Месяцев"],
                    ["manual_minutes", "Минут на ручное обращение"],
                  ] as const
                ).map(([k, label]) => (
                  <label key={k}>
                    {label}
                    <input
                      type="number"
                      min={1}
                      required
                      value={draft[k]}
                      onChange={(e) =>
                        setDraft({ ...draft, [k]: Number(e.target.value) })
                      }
                    />
                  </label>
                ))}
                {(
                  [
                    ["hosting_monthly_rub", "Хостинг в месяц, ₽"],
                    ["maintenance_monthly_rub", "Сопровождение в месяц, ₽"],
                    ["labor_hour_rub", "Час сотрудника, ₽"],
                  ] as const
                ).map(([k, label]) => (
                  <label key={k}>
                    {label}
                    <input
                      type="number"
                      min={0}
                      step="0.01"
                      placeholder="Не определено"
                      value={draft[k] ?? ""}
                      onChange={(e) =>
                        setDraft({ ...draft, [k]: e.target.value || null })
                      }
                    />
                  </label>
                ))}
                <label>
                  Предполагаемая доля автоматизации (0–1)
                  <input
                    type="number"
                    min={0}
                    max={1}
                    step="0.01"
                    required
                    value={draft.automation_share}
                    onChange={(e) =>
                      setDraft({ ...draft, automation_share: e.target.value })
                    }
                  />
                </label>
                <button className="button primary" type="submit">
                  Сохранить допущения
                </button>
              </fieldset>
            </form>
            <article className="settings-card">
              <h3>Расчёт за {data.configuration.settings.months} месяцев</h3>
              <dl className="metric-list">
                <dt>Постоянные расходы</dt>
                <dd>{value(data.forecast.fixed_forecast_rub)}</dd>
                <dt>Ручная нагрузка без агента</dt>
                <dd>{value(data.forecast.manual_hours, " ч")}</dd>
                <dt>Время при заданной доле автоматизации</dt>
                <dd>{value(data.forecast.assumed_freed_hours, " ч")}</dd>
                <dt>Расчётная стоимость этого времени</dt>
                <dd>{value(data.forecast.assumed_labor_value_rub)}</dd>
                <dt>За вычетом расходов решения</dt>
                <dd>{value(data.forecast.net_value_rub)}</dd>
                <dt>Платные embeddings</dt>
                <dd>0 вызовов · 0 ₽</dd>
              </dl>
              <p className="muted-copy">
                Сейчас поиск работает в PostgreSQL без платных embeddings.
                Загрузка источников и PDF используют тот же сервер.
                Электричество локального компьютера, разработка и последующее
                размещение не измерены. Новая инфраструктура не заказана.
              </p>
              <p className="muted-copy">
                Расчёт времени — сценарий, не доказанная экономия и не обещание
                сокращения штата. Тестовый пилот не измеряет долю автоматизации
                реальной поддержки.
              </p>
            </article>
          </div>
          <article className="settings-card">
            <h3>Основание переменной стоимости</h3>
            <p className="muted-copy">
              Одно сообщение клиента может вызвать несколько запросов модели. В
              расход входят все зафиксированные попытки. Неполные измерения
              видны отдельно и не заменяются нулями.
            </p>
            <div className="operation-history">
              {data.samples.map((s) => (
                <div key={s.conversation_id}>
                  <strong>{s.label}</strong>
                  <span>
                    {s.customer_messages} сообщений · {s.requests} запросов
                    модели · {value(s.cost_rub)}
                  </span>
                  <span>
                    {s.eligible
                      ? "Учтён в средней стоимости"
                      : "Измерение не завершено"}{" "}
                    · исход:{" "}
                    {s.outcome === "resolved"
                      ? "решён"
                      : s.outcome === "not_resolved"
                        ? "не решён"
                        : "не подтверждён"}
                  </span>
                  {!!(s.missing_cost || s.missing_usage) && (
                    <span>
                      Без стоимости: {s.missing_cost} · без usage:{" "}
                      {s.missing_usage}
                    </span>
                  )}
                </div>
              ))}
              {!data.samples.length && (
                <p>
                  Измерения пилота ещё не зарегистрированы. Средняя стоимость
                  пока неизвестна.
                </p>
              )}
            </div>
          </article>
        </>
      )}
    </section>
  );
}
