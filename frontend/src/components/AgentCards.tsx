import { ArrowUpRight, BadgePercent, Package, BookOpen } from "lucide-react";
import type { Message } from "../api";
import "../pages/agent.css";

export function money(value: string | null, currency: string | null) {
  if (!value || !currency) return "Цена уточняется";
  const [whole, part = ""] = value.split(".");
  return (
    whole.replace(/\B(?=(\d{3})+(?!\d))/g, " ") +
    "," +
    part.replace(/0+$/, "").padEnd(2, "0") +
    " " +
    ({ RUB: "₽", USD: "$", EUR: "€" }[currency] ?? currency)
  );
}
export function AgentCards({
  message,
  selected = [],
  onSelect,
}: {
  message: Message;
  selected?: string[];
  onSelect?: (offer_id: string, selected: boolean) => Promise<void>;
}) {
  const data = message.presentation,
    quote = data?.quote;
  return (
    <>
      {data?.offers?.map((offer) => (
        <article className="chat-product" key={offer.offer_id}>
          <div className="chat-card-label">
            <Package size={14} /> Предложение из каталога
          </div>
          <strong>{offer.name}</strong>
          <span className="chat-card-price">
            {offer.price_state === "positive"
              ? money(offer.price, offer.currency)
              : "Цена уточняется"}
          </span>
          <small>
            {offer.needs_confirmation
              ? "Наличие и условия требуют подтверждения"
              : "Цена из снимка; наличие уточнит менеджер"}
          </small>
          {offer.url && (
            <a href={offer.url} target="_blank" rel="noreferrer">
              Страница продукта <ArrowUpRight size={13} />
            </a>
          )}
          {onSelect && (
            <button
              className="select-offer"
              aria-pressed={selected.includes(offer.offer_id)}
              onClick={() =>
                void onSelect(
                  offer.offer_id,
                  !selected.includes(offer.offer_id),
                )
              }
            >
              {selected.includes(offer.offer_id)
                ? "Выбрано · убрать"
                : "Выбрать предложение"}
            </button>
          )}
        </article>
      ))}
      {quote && (
        <article className="chat-quote" aria-label="Предварительный расчёт">
          <div className="chat-card-label">
            <BadgePercent size={16} /> Предварительный расчёт
          </div>
          {quote.lines.map((line) => (
            <p key={line.offer_id}>
              {line.name}
              <span>
                {line.quantity} лиц. / пакет ×{" "}
                {money(line.unit_price, quote.currency)}
              </span>
            </p>
          ))}
          <dl>
            <dt>Исходная сумма</dt>
            <dd>{money(quote.subtotal, quote.currency)}</dd>
            <dt>Скидка {quote.discount_percent}%</dt>
            <dd>−{money(quote.discount_amount, quote.currency)}</dd>
            <dt className="quote-total">Итого</dt>
            <dd className="quote-total">
              {money(quote.total, quote.currency)}
            </dd>
          </dl>
          <small>НДС сверху не добавляется. Скидки не суммируются.</small>
          <small>{quote.notice}</small>
        </article>
      )}
      {!!message.evidence?.length && (
        <div className="chat-sources">
          <span>
            <BookOpen size={12} /> Источники
          </span>
          {message.evidence
            .filter((source) => source.url)
            .map((source, index) => (
              <a
                key={source.ref}
                href={source.url!}
                target="_blank"
                rel="noreferrer"
              >
                {index + 1}. {source.title}
                <ArrowUpRight size={11} />
              </a>
            ))}
        </div>
      )}
    </>
  );
}
