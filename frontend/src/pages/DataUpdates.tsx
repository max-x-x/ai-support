import { useEffect, useState } from "react";
import { api, type StaffSession } from "../api";
import { ErrorNote } from "../components/ui";
type Changes = {
  added: number;
  removed: number;
  changed: number;
  unchanged: number;
};
type Data = {
  schedules: {
    kind: string;
    enabled: boolean;
    revision: number;
    next_run_at: string;
  }[];
  jobs: {
    id: string;
    kind: string;
    trigger: string;
    status: string;
    created_at: string;
    checked_at: string | null;
    error_code: string | null;
    import_id: string | null;
    stats: { changes?: Changes } | null;
  }[];
  active: {
    kind: string;
    import_id: string;
    activated_at: string;
    finished_at: string;
    source_metadata: {
      catalog_date?: string;
      collected_at?: string;
      checked_at?: string;
    };
    stats: {
      catalog_date?: string;
      date?: string;
      collected_at?: string;
      changes?: Changes;
      auto_activated?: boolean;
    };
  }[];
};
const date = (value?: string | null) =>
  value ? new Date(value).toLocaleString("ru-RU") : "Нет данных";
const labels: Record<string, string> = {
  queued: "В очереди",
  fetching: "Загрузка источника",
  importing: "Проверка и импорт",
  unchanged: "Без изменений",
  succeeded: "Проверено",
  failed: "Ошибка",
  superseded: "Активная версия изменена — требуется проверка",
};
export function DataUpdates({ session }: { session: StaffSession }) {
  const [data, setData] = useState<Data | null>(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  async function load() {
    try {
      setData(await api<Data>("/staff/updates"));
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), 5000);
    return () => clearInterval(timer);
  }, []);
  async function change(path: string, body: unknown) {
    setBusy(true);
    try {
      await api(path, body, session.csrf);
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="updates-panel" aria-label="Обновления источников">
      <div className="card-heading">
        <div>
          <h3>Обновления источников</h3>
          <p className="muted-copy">
            Раз в сутки, пока локальный worker запущен. После сна компьютера
            выполняется одна пропущенная проверка.
          </p>
        </div>
        <button className="button secondary" onClick={() => void load()}>
          Проверить статус
        </button>
      </div>
      <ErrorNote message={error} />
      <div className="metrics-columns">
        {data?.schedules.map((s) => {
          const active = data.active.find((a) => a.kind === s.kind),
            job = data.jobs.find((j) => j.kind === s.kind),
            running =
              job && ["queued", "fetching", "importing"].includes(job.status);
          const sourceDate =
            active?.stats.catalog_date ??
            active?.stats.date ??
            active?.stats.collected_at ??
            active?.source_metadata.catalog_date ??
            active?.source_metadata.collected_at;
          const changes = active?.stats.changes;
          return (
            <article key={s.kind} className="settings-card">
              <h4>
                {s.kind === "catalog"
                  ? "Каталог Store"
                  : "База знаний Softline"}
              </h4>
              <dl className="metric-list">
                <dt>Дата данных</dt>
                <dd>{date(sourceDate)}</dd>
                <dt>Последняя проверка источника</dt>
                <dd>
                  {date(
                    data.jobs.find((j) => j.kind === s.kind && j.checked_at)
                      ?.checked_at,
                  )}
                </dd>
                <dt>Следующая проверка</dt>
                <dd>
                  {s.enabled ? date(s.next_run_at) : "Расписание выключено"}
                </dd>
                <dt>Активная версия</dt>
                <dd>
                  <code>{active?.import_id.slice(0, 8) ?? "Нет версии"}</code>
                </dd>
              </dl>
              {sourceDate &&
                Date.now() - new Date(sourceDate).getTime() > 48 * 3600000 && (
                  <p className="update-warning">
                    Дата данных старше 48 часов. Уточняйте актуальность условий.
                  </p>
                )}
              {job && (
                <p role="status">
                  {labels[job.status]} · {date(job.created_at)}
                  {job.error_code && (
                    <>
                      {" "}
                      · <code>{job.error_code}</code>. Рабочая версия сохранена.
                    </>
                  )}
                  {job.status === "succeeded" &&
                    job.import_id !== active?.import_id &&
                    " · Версия подготовлена, но не активна: проверьте импорты."}
                </p>
              )}
              {changes && (
                <p className="muted-copy">
                  Изменения активной версии: +{changes.added} добавлено · −
                  {changes.removed} удалено · {changes.changed} изменено.
                </p>
              )}
              <div className="operations-actions">
                <button
                  className="button secondary"
                  disabled={busy || !!running || session.user.role !== "admin"}
                  onClick={() =>
                    void change(`/staff/updates/${s.kind}/run`, {})
                  }
                >
                  Загрузить из источника
                </button>
                <label className="document-check">
                  <input
                    type="checkbox"
                    checked={s.enabled}
                    disabled={busy || session.user.role !== "admin"}
                    onChange={(e) =>
                      void change(`/staff/updates/${s.kind}/schedule`, {
                        enabled: e.target.checked,
                        expected_revision: s.revision,
                      })
                    }
                  />
                  Ежедневное обновление{" "}
                  {s.kind === "catalog" ? "каталога" : "знаний"}
                </label>
              </div>
            </article>
          );
        })}
      </div>
      {!!data?.jobs.length && (
        <details>
          <summary>История проверок источников</summary>
          <div className="operation-history">
            {data.jobs.map((j) => (
              <div key={j.id}>
                <span>
                  {date(j.created_at)} ·{" "}
                  {j.kind === "catalog" ? "Каталог" : "Знания"} ·{" "}
                  {j.trigger === "scheduled" ? "По расписанию" : "Вручную"}
                </span>
                <strong>{labels[j.status]}</strong>
                {j.error_code && <code>{j.error_code}</code>}
                {j.stats?.changes && (
                  <span>
                    +{j.stats.changes.added} / −{j.stats.changes.removed} /
                    изменено {j.stats.changes.changed}
                  </span>
                )}
              </div>
            ))}
          </div>
        </details>
      )}
    </section>
  );
}
