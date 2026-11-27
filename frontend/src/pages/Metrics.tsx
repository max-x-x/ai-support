import { useEffect, useState } from "react";
import { BarChart3, RefreshCw } from "lucide-react";
import { api } from "../api";
import { ErrorNote } from "../components/ui";
import { money } from "../components/AgentCards";
import { Measurements, type MeasurementsData } from "./Measurements";
type Data = {
  measurements: MeasurementsData;
  counts: {
    conversations: number;
    bot: number;
    manager: number;
    waiting: number;
    closed: number;
  };
  usage: {
    mode: string;
    requests: number;
    confirmed_cost_rub: string;
    unknown_requests: number;
    reserved_rub: string;
    tokens: number | null;
    missing_tokens: number;
  }[];
  sites: { site_id: string; name: string; conversations: number }[];
  turns: { status: string; count: number }[];
};
export function Metrics() {
  const [data, setData] = useState<Data | null>(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  async function load() {
    setBusy(true);
    try {
      setData(await api<Data>("/staff/metrics"));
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
  const live = data?.usage.find((u) => u.mode === "polza"),
    fixture = data?.usage.find((u) => u.mode === "fixture");
  return (
    <section className="workspace-section">
      <div className="section-intro">
        <div>
          <span className="eyebrow">ФАКТЫ ИЗ ЖУРНАЛА СОБЫТИЙ</span>
          <h2>Работа поддержки</h2>
          <p>
            За всё время локального стенда, включая проверки. Диалог и запрос
            модели считаются отдельно.
          </p>
        </div>
        <button
          className="button secondary"
          onClick={() => void load()}
          disabled={busy}
        >
          <RefreshCw size={16} />
          Обновить
        </button>
      </div>
      <ErrorNote message={error} />
      {!data ? (
        error ? (
          <p>Показатели недоступны. Повторите загрузку кнопкой «Обновить».</p>
        ) : (
          <p role="status">Собираем показатели…</p>
        )
      ) : (
        <>
          <div className="stats-row">
            {[
              ["Диалоги", data.counts.conversations],
              ["У ИИ", data.counts.bot],
              ["У менеджера", data.counts.manager],
              ["В очереди", data.counts.waiting],
            ].map(([label, value]) => (
              <article key={label}>
                <span>{label}</span>
                <strong>{value}</strong>
              </article>
            ))}
          </div>
          <div className="metrics-columns">
            <article className="settings-card">
              <div className="card-heading">
                <h3>Реальная модель · Polza</h3>
                <BarChart3 size={20} />
              </div>
              <dl className="metric-list">
                <dt>Подтверждённый расход</dt>
                <dd>{money(live?.confirmed_cost_rub ?? "0", "RUB")}</dd>
                <dt>Запросы модели</dt>
                <dd>{live?.requests ?? 0}</dd>
                <dt>Токены из usage</dt>
                <dd>
                  {live ? (live.tokens ?? "Нет данных") : 0}
                  {!!live?.missing_tokens &&
                    ` · без usage: ${live.missing_tokens}`}
                </dd>
                <dt>Неизвестная стоимость</dt>
                <dd>{live?.unknown_requests ?? 0} запросов</dd>
                <dt>Резерв до уточнения</dt>
                <dd>{money(live?.reserved_rub ?? "0", "RUB")}</dd>
              </dl>
              <p className="muted-copy">
                Отсутствие usage не считается нулевой стоимостью. Накопленные
                расходы не сбрасываются при смене разрешения.
              </p>
            </article>
            <article className="settings-card">
              <h3>Откуда обращаются</h3>
              <div className="site-metrics">
                {data.sites.map((s) => (
                  <div key={s.site_id}>
                    <span>{s.name}</span>
                    <strong>{s.conversations}</strong>
                    <meter
                      min={0}
                      max={Math.max(1, data.counts.conversations)}
                      value={s.conversations}
                      aria-label={`Диалоги ${s.name}`}
                    />
                  </div>
                ))}
                {!data.sites.length && (
                  <p>Появятся после первого сообщения клиента.</p>
                )}
              </div>
            </article>
          </div>
          <div className="measurement-note">
            <strong>
              Проверочный режим: {fixture?.requests ?? 0} запросов · без платной
              модели
            </strong>
            <p>
              Закрыто диалогов: {data.counts.closed}. Закрытие диалога само по
              себе не означает, что вопрос решён. Явные оценки клиента и
              менеджера показаны отдельно ниже.
            </p>
          </div>
          <Measurements data={data.measurements} />
        </>
      )}
    </section>
  );
}
