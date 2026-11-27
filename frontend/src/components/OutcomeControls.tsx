import { useRef, useState } from "react";
import { type Conversation, type ClientTransport, webTransport } from "../api";
import { ErrorNote } from "./ui";

export function OutcomeControls({
  conversation: c,
  csrf,
  staff = false,
  transport = webTransport,
  onUpdate,
}: {
  conversation: Conversation;
  csrf: string;
  staff?: boolean;
  transport?: ClientTransport;
  onUpdate: () => void;
}) {
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const lastCustomer = Math.max(
    0,
    ...c.messages.filter((m) => m.author_role === "customer").map((m) => m.seq),
  );
  const answer = c.messages.some(
    (m) =>
      m.seq > lastCustomer && ["assistant", "manager"].includes(m.author_role),
  );
  const retry = useRef({ key: "", id: crypto.randomUUID() });
  if (!lastCustomer || !answer) return null;
  async function choose(outcome: "resolved" | "not_resolved") {
    const key = `${c.id}:${lastCustomer}:${outcome}`;
    if (retry.current.key !== key)
      retry.current = { key, id: crypto.randomUUID() };
    setBusy(true);
    setError("");
    try {
      await transport.request(
        `/${staff ? "staff" : "client"}/conversations/${c.id}/outcome`,
        {
          outcome,
          request_id: retry.current.id,
          expected_customer_seq: lastCustomer,
          expected_epoch: staff ? c.owner_epoch : null,
        },
        csrf,
      );
      onUpdate();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="outcome-controls" aria-label="Оценка решения вопроса">
      <span>
        {staff ? "Оценка менеджера" : "Помог ли ответ решить вопрос?"}
      </span>
      <div>
        <button
          className="text-button"
          disabled={busy}
          onClick={() => void choose("resolved")}
        >
          Вопрос решён
        </button>
        <button
          className="text-button"
          disabled={busy}
          onClick={() => void choose("not_resolved")}
        >
          Вопрос не решён
        </button>
      </div>
      {c.outcome && (
        <small role="status">
          {c.outcome.actor_kind === "customer"
            ? "Оценка клиента"
            : "Оценка менеджера"}
          : {c.outcome.outcome === "resolved" ? "решён" : "не решён"}
        </small>
      )}
      <ErrorNote message={error} />
    </section>
  );
}
