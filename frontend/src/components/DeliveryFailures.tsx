import { useEffect, useRef, useState } from "react";
import { api, type StaffSession } from "../api";
import { ErrorNote } from "./ui";

type Failure = {
  id: number;
  conversation_id: string;
  channel: string;
  attempts: number;
  retry_generation: number;
  last_error: string | null;
  retryable: boolean;
};
type Page = { items: Failure[]; next_before: number | null };

export function DeliveryFailures({
  session,
  onRecovered,
}: {
  session: StaffSession;
  onRecovered: () => void;
}) {
  const [data, setData] = useState<Page | null>(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const [pages, setPages] = useState<(number | null)[]>([null]);
  const before = pages[pages.length - 1];
  const current = useRef(before),
    sequence = useRef(0);
  current.current = before;
  async function load() {
    const request = ++sequence.current;
    try {
      const result = await api<Page>(
        "/staff/deliveries" + (before ? `?before=${before}` : ""),
      );
      if (current.current === before && sequence.current === request) {
        setData(result);
        setError("");
      }
    } catch (e) {
      if (sequence.current === request) setError((e as Error).message);
    }
  }
  useEffect(() => {
    setData(null);
    void load();
    return () => {
      sequence.current++;
    };
  }, [before]);
  async function retry(item: Failure) {
    setBusy(true);
    try {
      await api(
        `/staff/deliveries/${item.id}/retry`,
        { expected_generation: item.retry_generation },
        session.csrf,
      );
      await load();
      onRecovered();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="settings-card" aria-label="Восстановление доставки">
      <div className="card-heading">
        <h3>Ошибки доставки</h3>
        <button
          className="button secondary"
          disabled={busy}
          onClick={() => void load()}
        >
          Обновить ошибки
        </button>
      </div>
      <p className="muted-copy">
        После устранения причины администратор может повторить доставку. Порядок
        сообщений сохраняется.
      </p>
      <ErrorNote message={error} />
      {data?.items.map((item) => (
        <article className="delivery-panel" key={item.id}>
          <div>
            <strong>
              Событие {item.id} · {item.channel}
            </strong>
            <p>
              Диалог {item.conversation_id.slice(0, 8)} · попыток:{" "}
              {item.attempts} · {item.last_error ?? "Ошибка транспорта"}
            </p>
            {!item.retryable && (
              <p>
                Канал требует сверки результата отправки. Повтор без защиты от
                дублей недоступен.
              </p>
            )}
            <button
              className="button secondary"
              disabled={
                busy || session.user.role !== "admin" || !item.retryable
              }
              onClick={() => void retry(item)}
            >
              Повторить доставку {item.id}
            </button>
          </div>
        </article>
      ))}
      {data?.items.length === 0 && (
        <p role="status">Ошибок на этой странице нет.</p>
      )}
      <div className="operations-actions">
        <button
          className="button secondary"
          disabled={busy || pages.length === 1}
          onClick={() => setPages(pages.slice(0, -1))}
        >
          Предыдущие ошибки
        </button>
        <button
          className="button secondary"
          disabled={busy || !data?.next_before}
          onClick={() =>
            data?.next_before && setPages([...pages, data.next_before])
          }
        >
          Следующие ошибки
        </button>
      </div>
    </section>
  );
}
