import { useEffect, useRef, useState } from "react";
import {
  ArrowUpRight,
  BookOpen,
  ClipboardList,
  Package,
  X,
} from "lucide-react";
import type { Conversation, ProductCard } from "../api";
import { money } from "./AgentCards";

const reasons: Record<string, string> = {
  requested: "Клиент попросил менеджера",
  agent_handoff: "Агент передал вопрос специалисту",
  agent_unavailable: "Агент не смог завершить ответ",
  source_changed: "Изменились источники",
  agent_disabled: "ИИ был выключен",
};
const requirements: Record<string, string> = {
  product: "Продукт",
  purpose: "Задача",
  users: "Пользователи",
  devices: "Устройства",
  term: "Срок",
  edition: "Редакция",
  platform: "Платформа",
  license_type: "Тип лицензии",
  organization: "Организация",
};
export function ConversationContext({
  conversation: c,
  onClose,
}: {
  conversation: Conversation | null;
  onClose: () => void;
}) {
  const panel = useRef<HTMLElement>(null);
  const [modal, setModal] = useState(
    () => window.matchMedia("(max-width: 1449px)").matches,
  );
  useEffect(() => {
    const query = window.matchMedia("(max-width: 1449px)");
    const change = () => setModal(query.matches);
    query.addEventListener("change", change);
    return () => query.removeEventListener("change", change);
  }, []);
  useEffect(() => {
    if (!modal) return;
    const previous = document.activeElement as HTMLElement | null;
    panel.current?.querySelector<HTMLButtonElement>("button")?.focus();
    return () => previous?.focus();
  }, [modal]);
  const offers = new Map<string, ProductCard>();
  const sources = new Map<
    string,
    NonNullable<Conversation["messages"][number]["evidence"]>[number]
  >();
  c?.messages.forEach((m) => {
    m.presentation?.offers?.forEach((o) => offers.set(o.offer_id, o));
    m.evidence?.forEach((s) => sources.set(s.ref, s));
  });
  const latest = c?.messages.filter((m) => m.author_role === "customer").at(-1);
  const raw = c?.handoff_reason ?? "",
    colon = raw.indexOf(":"),
    code = colon < 0 ? raw : raw.slice(0, colon),
    detail = colon < 0 ? "" : raw.slice(colon + 1).trim();
  return (
    <aside
      ref={panel}
      className="conversation-details"
      role={modal ? "dialog" : undefined}
      aria-modal={modal ? true : undefined}
      aria-label="Контекст диалога"
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          onClose();
          e.stopPropagation();
        }
        if (modal && e.key === "Tab") {
          const focusable = panel.current?.querySelectorAll<HTMLElement>(
            'button:not(:disabled),a[href],input,select,textarea,[tabindex="0"]',
          );
          if (!focusable?.length) return;
          const first = focusable[0],
            last = focusable[focusable.length - 1];
          if (e.shiftKey && document.activeElement === first) {
            e.preventDefault();
            last.focus();
          } else if (!e.shiftKey && document.activeElement === last) {
            e.preventDefault();
            first.focus();
          }
        }
      }}
    >
      <h2>
        Контекст диалога
        <button
          className="icon-button"
          aria-label="Закрыть сведения о диалоге"
          onClick={onClose}
        >
          <X size={18} />
        </button>
      </h2>
      {!c ? (
        <p className="details-placeholder">
          Выберите обращение, чтобы увидеть требования и предложения.
        </p>
      ) : (
        <>
          <div className="context-summary">
            <span className="section-icon">
              <ClipboardList size={20} />
            </span>
            <strong>{c.customer_name}</strong>
            <span>{c.site_name ?? "Softline Store"}</span>
            {c.embedding_origin && <small>{c.embedding_origin}</small>}
          </div>
          {raw && (
            <div className="handoff-note">
              <strong>{reasons[code] ?? "Вопрос передан менеджеру"}</strong>
              {detail && <p>{detail}</p>}
            </div>
          )}
          {latest && (
            <section className="context-block">
              <h3>Последний запрос</h3>
              <p className="context-excerpt">{latest.body}</p>
              <small>Из сообщения {latest.seq}</small>
            </section>
          )}
          <section className="context-block">
            <h3>Требования</h3>
            {Object.keys(c.requirements ?? {}).length ? (
              Object.entries(c.requirements ?? {}).map(([key, f]) => (
                <div className="context-fact" key={key}>
                  <strong>{requirements[key] ?? key}</strong>
                  <span>{f.value}</span>
                  <small>
                    Сообщение {f.seq}: «{f.evidence_text}»
                  </small>
                </div>
              ))
            ) : (
              <p className="muted-copy">
                Требования ещё не уточнены. Переписка доступна в центре.
              </p>
            )}
          </section>
          <section className="context-block">
            <h3>
              <Package size={15} /> Выбор клиента
            </h3>
            {c.selected_offers?.length ? (
              c.selected_offers.map((o) => (
                <div className="context-product selected" key={o.offer_id}>
                  <strong>{o.name}</strong>
                  <span>Выбрано клиентом · условия уточняются</span>
                </div>
              ))
            ) : (
              <p className="muted-copy">Клиент пока не отметил предложение.</p>
            )}
          </section>
          <section className="context-block">
            <h3>Обсуждаемые продукты</h3>
            {offers.size ? (
              [...offers.values()].slice(-5).map((o) => (
                <article className="context-product" key={o.offer_id}>
                  <strong>{o.name}</strong>
                  <span>
                    {o.price_state === "positive"
                      ? money(o.price, o.currency)
                      : "Цена уточняется"}
                  </span>
                  {o.url && (
                    <a href={o.url} target="_blank" rel="noreferrer">
                      Открыть продукт <ArrowUpRight size={13} />
                    </a>
                  )}
                </article>
              ))
            ) : (
              <p className="muted-copy">
                Здесь появятся карточки из ответов агента.
              </p>
            )}
          </section>
          <section className="context-block">
            <h3>
              <BookOpen size={15} /> Источники в переписке
            </h3>
            {sources.size ? (
              [...sources.values()].slice(-8).map((s) => (
                <a
                  className="context-source"
                  key={s.ref}
                  href={s.url ?? undefined}
                  target="_blank"
                  rel="noreferrer"
                >
                  {s.title}
                  <ArrowUpRight size={12} />
                </a>
              ))
            ) : (
              <p className="muted-copy">Источники ещё не использовались.</p>
            )}
          </section>
          <p className="context-footnote">
            Данные из сохранённой истории. Перед новым предложением проверяйте
            актуальность каталога.
          </p>
        </>
      )}
    </aside>
  );
}
