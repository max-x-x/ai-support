import { useState } from "react";
import { api } from "../api";
import { ErrorNote } from "../components/ui";
export type MeasurementsData = {
  volume: {
    customer_messages: number;
    assistant_messages: number;
    manager_messages: number;
  };
  outcomes: { actor_kind: string; outcome: string; count: number }[];
  first_reply: {
    measured: number;
    waiting: number;
    p50_seconds: number | null;
    p95_seconds: number | null;
  };
  complete_reply: {
    mode: string;
    measured: number;
    p50_seconds: number | null;
    p95_seconds: number | null;
  }[];
  handoffs: { reason: string; conversations: number }[];
  errors: { code: string; count: number }[];
  tools: { name: string; calls: number }[];
  sources: { kind: string; evidence_records: number; versions: number }[];
  health: {
    worker_last_seen: string | null;
    pending_deliveries: number;
    failed_deliveries: number;
    pending_turns: number;
    pending_updates: number;
  };
  models: {
    mode: string;
    model: string;
    requests: number;
    non_completed: number;
    first_content_samples: number;
    first_content_p50_seconds: number | null;
    tokens: Record<string, { known: number; missing_requests: number }>;
  }[];
  recent_turns: {
    id: string;
    conversation_id: string;
    status: string;
    error_code: string | null;
    created_at: string;
  }[];
};
type Trace = {
  turns: {
    id: string;
    input_seq: number;
    status: string;
    error_code: string | null;
    created_at: string;
    started_at: string | null;
    finished_at: string | null;
    tools: { name: string }[];
    sources: { ref: string; version: string }[];
    requests: {
      id: string;
      model: string;
      mode: string;
      status: string;
      cost_rub: string | null;
      started_at: string;
      finished_at: string | null;
      usage: {
        prompt_tokens: number | null;
        completion_tokens: number | null;
        total_tokens: number | null;
      };
    }[];
  }[];
};
const seconds = (v: number | null) =>
  v === null
    ? "Нет измерения"
    : v.toLocaleString("ru-RU", { maximumFractionDigits: 2 }) + " с";
export function Measurements({ data: d }: { data: MeasurementsData }) {
  const [trace, setTrace] = useState<Trace | null>(null),
    [error, setError] = useState("");
  const count = (actor: string, outcome: string) =>
    d.outcomes.find((o) => o.actor_kind === actor && o.outcome === outcome)
      ?.count ?? 0;
  return (
    <>
      <div className="stats-row">
        {[
          ["Сообщения клиентов", d.volume.customer_messages],
          ["Клиент подтвердил решение", count("customer", "resolved")],
          ["Клиент: не решено", count("customer", "not_resolved")],
          ["Менеджер: решено", count("staff", "resolved")],
        ].map(([label, v]) => (
          <article key={label}>
            <span>{label}</span>
            <strong>{v}</strong>
          </article>
        ))}
      </div>
      <p className="muted-copy">
        Оценка относится к последнему вопросу. Новая реплика клиента делает
        прежнюю оценку исторической. Отсутствие передачи или закрытый диалог не
        считаются подтверждением решения.
      </p>
      <div className="metrics-columns">
        <article className="settings-card">
          <h3>Скорость ответа</h3>
          <dl className="metric-list">
            <dt>Первый содержательный ответ, медиана</dt>
            <dd>{seconds(d.first_reply.p50_seconds)}</dd>
            <dt>Первый ответ, 95-й процентиль</dt>
            <dd>{seconds(d.first_reply.p95_seconds)}</dd>
            <dt>Диалогов с ответом / без ответа</dt>
            <dd>
              {d.first_reply.measured} / {d.first_reply.waiting}
            </dd>
            {d.complete_reply.map((l) => (
              <div className="metric-subgroup" key={l.mode}>
                <dt>
                  Полный ответ {l.mode} · {l.measured} ходов
                </dt>
                <dd>
                  {seconds(l.p50_seconds)} / p95 {seconds(l.p95_seconds)}
                </dd>
              </div>
            ))}
          </dl>
          <p className="muted-copy">
            Первый ответ: от первой реплики до первой опубликованной реплики ИИ
            или менеджера. Полный ответ ИИ: от входящей реплики до публикации
            готового ответа, включая очередь и инструменты. В чате ответ
            появляется целиком.
          </p>
        </article>
        <article className="settings-card">
          <h3>Состояние обработки</h3>
          <dl className="metric-list">
            <dt>Worker</dt>
            <dd>
              {d.health.worker_last_seen &&
              Date.now() - new Date(d.health.worker_last_seen).getTime() < 10000
                ? "На связи"
                : "Нет свежего heartbeat"}
            </dd>
            <dt>Доставка: очередь / ошибки</dt>
            <dd>
              {d.health.pending_deliveries} / {d.health.failed_deliveries}
            </dd>
            <dt>Незавершённые ходы ИИ</dt>
            <dd>{d.health.pending_turns}</dd>
            <dt>Обновления данных в работе</dt>
            <dd>{d.health.pending_updates}</dd>
          </dl>
          <details>
            <summary>Ошибки и причины передачи</summary>
            <div className="operation-history">
              {d.errors.map((e) => (
                <div key={e.code}>
                  <code>{e.code}</code>
                  <span>{e.count} ходов</span>
                </div>
              ))}
              {d.handoffs.map((h) => (
                <div key={h.reason}>
                  <code>{h.reason}</code>
                  <span>
                    {h.conversations} диалогов с этой последней причиной
                  </span>
                </div>
              ))}
            </div>
          </details>
        </article>
      </div>
      <article className="settings-card">
        <h3>Модели, инструменты и источники</h3>
        {d.models.map((m) => (
          <div className="model-measurement" key={m.mode + m.model}>
            <h4>
              {m.model} · {m.mode}
            </h4>
            <p>
              {m.requests} запросов · {m.non_completed} не завершились успешно.
              Первый текст модели: {seconds(m.first_content_p50_seconds)},{" "}
              {m.first_content_samples} измерений.
            </p>
            <div className="operation-history">
              {Object.entries(m.tokens).map(([k, t]) => (
                <div key={k}>
                  <code>{k}</code>
                  <span>
                    {t.known.toLocaleString("ru-RU")} подтверждено · без данных:{" "}
                    {t.missing_requests} запросов
                  </span>
                </div>
              ))}
            </div>
          </div>
        ))}
        <p className="muted-copy">
          Первый текст модели — внутренняя задержка, он ещё не отправлен
          клиенту. Вызовы инструментов и скрытые рассуждения в неё не
          включаются.
        </p>
        <details>
          <summary>Использованные инструменты и источники</summary>
          <div className="operation-history">
            {d.tools.map((t) => (
              <div key={t.name}>
                <code>{t.name}</code>
                <span>{t.calls} вызовов</span>
              </div>
            ))}
            {d.sources.map((s) => (
              <div key={s.kind}>
                <span>{s.kind}</span>
                <span>
                  {s.evidence_records} записей источников · {s.versions} версий
                </span>
              </div>
            ))}
          </div>
        </details>
      </article>
      <article className="settings-card">
        <h3>Последние ходы</h3>
        <p className="muted-copy">
          Диагностика показывает длительности, usage, инструменты и версии
          источников. Тексты переписки, реквизиты и рассуждения модели здесь не
          отображаются.
        </p>
        <ErrorNote message={error} />
        <div className="operation-history">
          {d.recent_turns.map((t) => (
            <div key={t.id}>
              <span>
                {new Date(t.created_at).toLocaleString("ru-RU")} · {t.status}
              </span>
              <code>{t.error_code ?? t.id.slice(0, 8)}</code>
              <button
                className="text-button"
                onClick={() =>
                  void api<Trace>(
                    `/staff/conversations/${t.conversation_id}/trace`,
                  )
                    .then((r) => {
                      setTrace(r);
                      setError("");
                    })
                    .catch((e) => setError(e.message))
                }
              >
                Диагностика диалога {t.conversation_id.slice(0, 8)}
              </button>
            </div>
          ))}
        </div>
        {trace && (
          <section className="trace-panel" aria-label="Диагностика диалога">
            <button className="text-button" onClick={() => setTrace(null)}>
              Скрыть диагностику
            </button>
            {trace.turns.map((t) => (
              <details key={t.id}>
                <summary>
                  Ход {t.input_seq} · {t.status}
                </summary>
                <p>{t.error_code}</p>
                <p>
                  Ход с очередью:{" "}
                  {seconds(
                    t.finished_at
                      ? (Date.parse(t.finished_at) - Date.parse(t.created_at)) /
                          1000
                      : null,
                  )}
                </p>
                <p>
                  Инструменты:{" "}
                  {t.tools.map((x) => x.name).join(", ") || "Не вызывались"}
                </p>
                {t.sources.map((s) => (
                  <p key={s.ref}>
                    <code>{s.ref}</code> · версия <code>{s.version}</code>
                  </p>
                ))}
                {t.requests.map((r) => (
                  <p key={r.id}>
                    {r.model} · {r.mode} · {r.status} ·{" "}
                    {r.cost_rub === null
                      ? "Стоимость неизвестна"
                      : `${r.cost_rub} ₽`}{" "}
                    · токены {r.usage.prompt_tokens ?? "?"} /{" "}
                    {r.usage.completion_tokens ?? "?"} · вызов{" "}
                    {seconds(
                      r.finished_at
                        ? (Date.parse(r.finished_at) -
                            Date.parse(r.started_at)) /
                            1000
                        : null,
                    )}
                  </p>
                ))}
              </details>
            ))}
          </section>
        )}
      </article>
    </>
  );
}
