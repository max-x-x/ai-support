import { ArrowUpRight, BadgePercent, Package, BookOpen } from "lucide-react";
import type { Message, ProductCard } from "../api";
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

function OfferSelection({
  offer,
  selected,
  onSelect,
}: {
  offer: ProductCard;
  selected: boolean;
  onSelect: (offer_id: string, selected: boolean) => Promise<void>;
}) {
  return (
    <button
      className="select-offer"
      aria-pressed={selected}
      onClick={() => void onSelect(offer.offer_id, !selected)}
    >
      {selected ? "Выбрано · убрать" : "Выбрать предложение"}
    </button>
  );
}

export function AgentCards({
  message,
  selected = [],
  onSelect,
  compact = false,
}: {
  message: Message;
  selected?: string[];
  onSelect?: (offer_id: string, selected: boolean) => Promise<void>;
  compact?: boolean;
}) {
  const data = message.presentation,
    quote = data?.quote;
  const sources = message.evidence?.filter((source) => source.url) ?? [];
  const sourceLinks = sources.map((source, index) => (
    <a key={source.ref} href={source.url!} target="_blank" rel="noreferrer">
      {index + 1}. {source.title}
      <ArrowUpRight size={11} />
    </a>
  ));
  const sourceList =
    sourceLinks.length > 0 &&
    (compact ? (
      <details className="chat-sources">
        <summary>Источники</summary>
        {sourceLinks}
      </details>
    ) : (
      <div className="chat-sources">
        <span>
          <BookOpen size={12} /> Источники
        </span>
        {sourceLinks}
      </div>
    ));
  const offer = data?.offers?.length === 1 ? data.offers[0] : undefined;
  const line = quote?.lines.length === 1 ? quote.lines[0] : undefined;

  if (
    compact &&
    offer &&
    line &&
    quote &&
    line.offer_id === offer.offer_id &&
    offer.price_state === "positive" &&
    offer.currency === quote.currency
  ) {
    return (
      <article
        className="chat-product chat-quote chat-offer-combined"
        aria-label="Предварительный расчёт"
      >
        <div className="chat-offer-heading">
          <span className="chat-offer-mark">
            <Package size={18} aria-hidden="true" />
          </span>
          <div>
            <strong>{offer.name}</strong>
            <span>Предварительный расчёт · {line.quantity} шт.</span>
          </div>
        </div>
        <div className="chat-offer-estimate">
          <div className="chat-offer-price">
            <div>
              {quote.discount_percent > 0 && (
                <>
                  <s>{money(quote.subtotal, quote.currency)}</s>
                  <span className="chat-discount">
                    −{quote.discount_percent}%
                  </span>
                </>
              )}
            </div>
            <strong>{money(quote.total, quote.currency)}</strong>
            {quote.discount_percent > 0 && (
              <small>
                Скидка {money(quote.discount_amount, quote.currency)}
              </small>
            )}
          </div>
          {onSelect && (
            <OfferSelection
              offer={offer}
              selected={selected.includes(offer.offer_id)}
              onSelect={onSelect}
            />
          )}
        </div>
        <div className="chat-offer-disclosures">
          {sourceList}
          <details className="chat-quote-details">
            <summary>Условия расчёта</summary>
            <small>
              Цена за единицу {money(line.unit_price, quote.currency)}
            </small>
            <small>
              {offer.needs_confirmation
                ? "Наличие и условия требуют подтверждения"
                : "Цена из снимка; наличие уточнит менеджер"}
            </small>
            <small>НДС сверху не добавляется. Скидки не суммируются.</small>
            {quote.notice && <small>{quote.notice}</small>}
            {offer.url && (
              <a href={offer.url} target="_blank" rel="noreferrer">
                Страница продукта <ArrowUpRight size={13} />
              </a>
            )}
          </details>
        </div>
      </article>
    );
  }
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
            <OfferSelection
              offer={offer}
              selected={selected.includes(offer.offer_id)}
              onSelect={onSelect}
            />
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
      {sourceList}
    </>
  );
}
