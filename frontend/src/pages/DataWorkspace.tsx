import { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  CheckCircle2,
  ChevronRight,
  Clock3,
  Database,
  Download,
  FileText,
  Layers,
  Package,
  RefreshCw,
  Search,
  ShieldCheck,
  X,
} from "lucide-react";
import { api } from "../api";
import { DataUpdates } from "./DataUpdates";
import type { StaffSession } from "../api";
import { ErrorNote } from "../components/ui";
import "./data.css";

type Version = {
  id: string;
  source_sha256: string;
  source_metadata: { catalog_date?: string; label: string };
  stats: Record<string, number | string>;
};
type Offer = {
  offer_id: string;
  name: string;
  vendor: string;
  vendor_code: string;
  product_type: string;
  url: string | null;
  price: string | null;
  price_state: string;
  currency: string | null;
  available: boolean | null;
  needs_confirmation: boolean;
  license_kind: string;
  license: Record<string, unknown>;
  flags: string[];
  version: string;
  group_id: string | null;
  product_key: string;
};
type OfferDetail = Offer & {
  attributes: Record<string, (string | null)[]>;
  params: { name: string; value: string; unit: string | null }[];
  description: string;
  category_name: string;
  price_raw: string;
  currency_raw: string;
  current: boolean;
  provenance: {
    source_sha256: string;
    source_metadata: { catalog_date: string };
  };
};
type Result<T> = {
  version: Version | null;
  items: T[];
  total: number;
  limit: number;
  offset: number;
};
type Chunk = {
  chunk_id: string;
  source_id: string;
  heading: string;
  body: string;
  url: string;
  content_hash: string;
  title: string;
  product: string;
  audience: string;
  fetched_at: string;
  version: string;
};
type KnowledgeSource = {
  source_id: string;
  title: string;
  url: string;
  product: string;
  audience: string;
  state: string;
  content_hash: string;
  fetched_at: string;
  links: { status: string; url: string | null; text: string }[];
};
type ImportRun = {
  id: string;
  kind: string;
  status: string;
  active: boolean;
  progress: number;
  stats: Record<string, number | string | boolean>;
  source_sha256: string;
  requested_at: string;
  error_code: string | null;
  error_message: string | null;
};
type Imports = {
  sources: Record<
    string,
    { label: string; bytes: number; sha256: string; articles?: number }
  >;
  runs: ImportRun[];
};
const products: Record<string, string> = {
  store: "Store · покупателям",
  lk: "Личный кабинет",
  id: "Softline ID",
};
const licenses: Record<string, string> = {
  new: "Новая лицензия",
  renewal: "Продление",
  upgrade: "Обновление версии",
  unknown: "Тип требует уточнения",
};
const states: Record<string, string> = {
  queued: "В очереди",
  running: "Загружается",
  succeeded: "Проверен",
  failed: "Ошибка импорта",
};
const date = (value: string) =>
  new Date(value).toLocaleString("ru-RU", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
function money(value: string | null, currency: string | null) {
  if (!value || !currency) return "Цена уточняется";
  const [whole, fraction = ""] = value.split(".");
  return (
    whole.replace(/\B(?=(\d{3})+(?!\d))/g, " ") +
    "," +
    fraction.replace(/0+$/, "").padEnd(2, "0") +
    " " +
    ({ RUB: "₽", USD: "$", EUR: "€" }[currency] ?? currency)
  );
}
function useDebounced(value: string) {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setDebounced(value), 250);
    return () => clearTimeout(id);
  }, [value]);
  return debounced;
}
function Pager({
  total,
  offset,
  onPage,
}: {
  total: number;
  offset: number;
  onPage: (v: number) => void;
}) {
  return (
    <div className="data-pager">
      <span>
        {total
          ? `${offset + 1}–${Math.min(offset + 24, total)} из ${total.toLocaleString("ru-RU")}`
          : "Ничего не найдено"}
      </span>
      <div>
        <button
          className="icon-button"
          aria-label="Предыдущая страница"
          disabled={!offset}
          onClick={() => onPage(Math.max(0, offset - 24))}
        >
          <ArrowLeft size={17} />
        </button>
        <button
          className="icon-button"
          aria-label="Следующая страница"
          disabled={offset + 24 >= total}
          onClick={() => onPage(offset + 24)}
        >
          <ArrowRight size={17} />
        </button>
      </div>
    </div>
  );
}
function Empty({ kind }: { kind: "catalog" | "knowledge" }) {
  return (
    <div className="data-empty">
      <Database size={38} />
      <h2>
        {kind === "catalog"
          ? "Каталог ещё не загружен"
          : "База знаний ещё не загружена"}
      </h2>
      <p>
        Администратор может загрузить подготовленный снимок в разделе «Импорты».
      </p>
    </div>
  );
}

export function DataWorkspace({
  mode,
  session,
}: {
  mode: "catalog" | "knowledge" | "imports";
  session: StaffSession;
}) {
  return mode === "catalog" ? (
    <CatalogPanel />
  ) : mode === "knowledge" ? (
    <KnowledgePanel session={session} />
  ) : (
    <ImportsPanel session={session} />
  );
}

function CatalogPanel() {
  const [q, setQ] = useState(""),
    [product, setProduct] = useState(""),
    [license, setLicense] = useState(""),
    [vendor, setVendor] = useState(""),
    [category, setCategory] = useState(""),
    [price, setPrice] = useState(""),
    [offset, setOffset] = useState(0),
    [result, setResult] = useState<Result<Offer> | null>(null),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(true),
    [detail, setDetail] = useState<OfferDetail | null>(null),
    [opening, setOpening] = useState<string | null>(null),
    [facets, setFacets] = useState<{
      vendors: { vendor: string; count: number }[];
      categories: { category_id: string; name: string; count: number }[];
    }>({ vendors: [], categories: [] });
  const query = useDebounced(q),
    requestSerial = useRef(0);
  useEffect(() => {
    if (!detail) return;
    const previous = document.activeElement as HTMLElement | null;
    const drawer = document.querySelector<HTMLElement>(".data-drawer");
    const focusable = () =>
      Array.from(
        drawer?.querySelectorAll<HTMLElement>(
          "button:not(:disabled),a[href],summary,[tabindex='0']",
        ) ?? [],
      );
    focusable()[0]?.focus();
    const trap = (event: KeyboardEvent) => {
      if (event.key !== "Tab") return;
      const targets = focusable().filter(
        (item) => item.getClientRects().length > 0,
      );
      const first = targets[0],
        last = targets.at(-1);
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last?.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first?.focus();
      }
    };
    document.addEventListener("keydown", trap);
    return () => {
      document.removeEventListener("keydown", trap);
      previous?.focus();
    };
  }, [detail]);
  useEffect(() => {
    void api<typeof facets>("/staff/catalog/facets")
      .then(setFacets)
      .catch((e) => setError(e.message));
  }, []);
  useEffect(() => {
    setOffset(0);
  }, [query, product, license, vendor, category, price]);
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError("");
    const params = new URLSearchParams({ q: query, offset: String(offset) });
    for (const [k, v] of Object.entries({
      product_type: product,
      license_kind: license,
      vendor,
      category,
      price_state: price,
    }))
      if (v) params.set(k, v);
    api<Result<Offer>>("/staff/catalog/search?" + params)
      .then((r) => {
        if (!cancelled) setResult(r);
      })
      .catch((e) => {
        if (!cancelled) setError(e.message);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [query, product, license, vendor, category, price, offset]);
  async function open(offer: Offer) {
    const serial = ++requestSerial.current;
    setOpening(offer.offer_id);
    try {
      const r = await api<OfferDetail>(
        `/staff/catalog/items/${encodeURIComponent(offer.offer_id)}?version=${offer.version}`,
      );
      if (serial === requestSerial.current) setDetail(r);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      if (serial === requestSerial.current) setOpening(null);
    }
  }
  function close() {
    requestSerial.current++;
    setDetail(null);
    setOpening(null);
  }
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return (
    <section className="data-workspace">
      <div className="data-intro">
        <div>
          <div className="eyebrow">ТОЧНЫЕ ДАННЫЕ ДЛЯ КОНСУЛЬТАЦИИ</div>
          <h2>Каталог решений</h2>
          <p>Каждая редакция, лицензия и пакет — отдельное предложение.</p>
        </div>
        {result?.version && (
          <div className="data-total">
            <strong>
              {Number(result.version.stats.offers ?? 0).toLocaleString("ru-RU")}
            </strong>
            <span>предложений в снимке</span>
          </div>
        )}
      </div>
      {result?.version && (
        <div className="snapshot-notice">
          <Clock3 size={17} />
          <div>
            <strong>
              Снимок от{" "}
              {String(
                result.version.stats.catalog_date ??
                  result.version.source_metadata.catalog_date,
              )}
            </strong>
            <span>
              Цена сохранена из каталога. Наличие и сроки требуют проверки; это
              не остатки магазина в реальном времени.
            </span>
          </div>
          <span className="version-pill">{result.version.id.slice(0, 8)}</span>
        </div>
      )}
      <div className="data-toolbar">
        <label className="data-search">
          <Search size={19} />
          <input
            aria-label="Поиск каталога"
            placeholder="Название, точный артикул или ID — например, MDaemon"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          {q && (
            <button
              aria-label="Очистить поиск"
              className="icon-button"
              onClick={() => setQ("")}
            >
              <X size={15} />
            </button>
          )}
        </label>
        <span className="search-mode">Точный + лексический поиск</span>
      </div>
      <div className="data-filters">
        <label>
          Продукт
          <select value={product} onChange={(e) => setProduct(e.target.value)}>
            <option value="">Все продукты</option>
            <option value="software">Программное обеспечение</option>
            <option value="hardware">Оборудование</option>
            <option value="unknown">Не определён</option>
          </select>
        </label>
        <label>
          Лицензия
          <select value={license} onChange={(e) => setLicense(e.target.value)}>
            <option value="">Все типы</option>
            <option value="new">Новая лицензия</option>
            <option value="renewal">Продление</option>
            <option value="upgrade">Обновление версии</option>
            <option value="unknown">Не определён</option>
          </select>
        </label>
        <label>
          Производитель
          <select value={vendor} onChange={(e) => setVendor(e.target.value)}>
            <option value="">Все производители</option>
            {facets.vendors.map((v) => (
              <option key={v.vendor} value={v.vendor}>
                {v.vendor} ({v.count})
              </option>
            ))}
          </select>
        </label>
        <label>
          Категория
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
          >
            <option value="">Все категории</option>
            {facets.categories.map((c) => (
              <option key={c.category_id} value={c.category_id}>
                {c.name} ({c.count})
              </option>
            ))}
          </select>
        </label>
        <label>
          Цена
          <select value={price} onChange={(e) => setPrice(e.target.value)}>
            <option value="">Любая</option>
            <option value="positive">Указана в снимке</option>
            <option value="zero">Нулевая заглушка</option>
            <option value="missing">Не указана</option>
            <option value="invalid">Ошибка источника</option>
          </select>
        </label>
      </div>
      <ErrorNote message={error} />
      {loading && (
        <div className="data-loading" role="status">
          Ищем предложения…
        </div>
      )}
      {result && !result.version ? (
        <Empty kind="catalog" />
      ) : (
        result && (
          <>
            <Pager total={result.total} offset={offset} onPage={setOffset} />
            <div className={`offer-grid ${loading ? "is-loading" : ""}`}>
              {result.items.map((offer) => (
                <button
                  className="offer-card"
                  key={offer.offer_id}
                  onClick={() => void open(offer)}
                >
                  <div className="offer-top">
                    <span className="product-icon">
                      <Package size={22} />
                    </span>
                    <span>
                      {offer.product_type === "software"
                        ? "Программное обеспечение"
                        : offer.product_type === "hardware"
                          ? "Оборудование"
                          : "Продукт"}
                    </span>
                    <ChevronRight size={16} />
                  </div>
                  <div className="offer-vendor">{offer.vendor}</div>
                  <h3>{offer.name}</h3>
                  <div className="offer-identifiers">
                    ID {offer.offer_id}{" "}
                    <span>
                      {offer.vendor_code
                        ? `Артикул ${offer.vendor_code}`
                        : "Артикул не указан"}
                    </span>
                  </div>
                  <div className="offer-license">
                    <Layers size={13} />
                    {licenses[offer.license_kind]}
                  </div>
                  <div className="offer-price">
                    <strong>
                      {offer.price_state === "positive"
                        ? money(offer.price, offer.currency)
                        : "Цена уточняется"}
                    </strong>
                    <span>
                      {offer.needs_confirmation
                        ? "Требуется подтверждение менеджера"
                        : "Цена из снимка каталога"}
                    </span>
                  </div>
                  <div className="offer-bottom">
                    {opening === offer.offer_id
                      ? "Открываем…"
                      : "Сведения и источник"}
                    <ArrowUpRight size={15} />
                  </div>
                </button>
              ))}
            </div>
            {!result.items.length && !loading && (
              <div className="data-empty small">
                <Search size={30} />
                <h3>Подходящих предложений не найдено</h3>
                <p>
                  Проверьте название, редакцию или фильтры. Другую лицензию
                  автоматически не подставляем.
                </p>
              </div>
            )}
            <Pager total={result.total} offset={offset} onPage={setOffset} />
          </>
        )
      )}
      {detail && (
        <div className="data-drawer-backdrop" onClick={close}>
          <section
            className="data-drawer"
            role="dialog"
            aria-modal="true"
            aria-label="Предложение каталога"
            onClick={(e) => e.stopPropagation()}
          >
            <header>
              <span className="eyebrow">ПРЕДЛОЖЕНИЕ · {detail.offer_id}</span>
              <button
                className="icon-button"
                aria-label="Закрыть предложение"
                onClick={close}
              >
                <X size={20} />
              </button>
            </header>
            <div className="detail-body">
              <span className="detail-vendor">{detail.vendor}</span>
              <h2>{detail.name}</h2>
              <div className="detail-price">
                <strong>
                  {detail.price_state === "positive"
                    ? money(detail.price, detail.currency)
                    : "Цена уточняется"}
                </strong>
                <p>
                  {detail.price_state === "zero"
                    ? "В исходнике указано 0.00. Это не означает бесплатный продукт."
                    : detail.needs_confirmation
                      ? "Наличие и возможность покупки подтверждает менеджер."
                      : "Конечная цена из снимка. НДС сверху не добавляется."}
                </p>
              </div>
              {!detail.current && (
                <ErrorNote message="Вы просматриваете архивную версию предложения." />
              )}
              <dl className="product-facts">
                <dt>Артикул</dt>
                <dd>{detail.vendor_code || "Не указан в источнике"}</dd>
                <dt>Категория</dt>
                <dd>{detail.category_name || "Не указана"}</dd>
                <dt>Группа продукта</dt>
                <dd>{detail.group_id || "Отдельное предложение"}</dd>
                <dt>Наличие в источнике</dt>
                <dd>
                  {detail.available === true
                    ? "available=true"
                    : detail.available === false
                      ? "available=false · требует уточнения"
                      : "Не указано"}
                </dd>
                <dt>Тип лицензии</dt>
                <dd>{licenses[detail.license_kind]}</dd>
              </dl>
              <h3>Параметры лицензии и продукта</h3>
              <dl className="product-attributes">
                {Object.entries(detail.attributes).map(([name, values]) => (
                  <div key={name}>
                    <dt>{name}</dt>
                    <dd>
                      {values.map((v) => v ?? "Не определено").join(" · ")}
                    </dd>
                  </div>
                ))}
              </dl>
              {detail.description && (
                <>
                  <h3>Описание</h3>
                  <p className="product-description">{detail.description}</p>
                </>
              )}
              <details className="raw-parameters">
                <summary>Исходные параметры без изменений</summary>
                {detail.params.map((p, i) => (
                  <div key={i}>
                    <strong>{p.name}</strong>
                    <span>
                      {p.value || "Пустое значение"}
                      {p.unit ? ` ${p.unit}` : ""}
                    </span>
                  </div>
                ))}
              </details>
              <div className="source-proof">
                <ShieldCheck size={19} />
                <div>
                  <strong>Проверяемый источник</strong>
                  <span>
                    Версия {detail.version.slice(0, 8)} · SHA-256{" "}
                    {detail.provenance.source_sha256.slice(0, 16)}…
                  </span>
                  <span>
                    Исходная цена: {detail.price_raw ?? "нет"}{" "}
                    {detail.currency_raw}
                  </span>
                  {detail.url && (
                    <a href={detail.url} target="_blank" rel="noreferrer">
                      Открыть страницу продукта <ArrowUpRight size={14} />
                    </a>
                  )}
                </div>
              </div>
            </div>
          </section>
        </div>
      )}
    </section>
  );
}

function KnowledgePanel({ session }: { session: StaffSession }) {
  const [q, setQ] = useState(""),
    [product, setProduct] = useState("store"),
    [view, setView] = useState("search"),
    [offset, setOffset] = useState(0),
    [result, setResult] = useState<Result<Chunk> | null>(null),
    [sources, setSources] = useState<KnowledgeSource[]>([]),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(false),
    [expanded, setExpanded] = useState<string | null>(null),
    [busy, setBusy] = useState<string | null>(null),
    [revision, setRevision] = useState(0);
  const query = useDebounced(q);
  useEffect(() => {
    setOffset(0);
    setExpanded(null);
  }, [query, product, view]);
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError("");
    const request =
      view === "search"
        ? api<Result<Chunk>>(
            `/staff/knowledge/search?${new URLSearchParams({ q: query, product, offset: String(offset) })}`,
          ).then((r) => {
            if (!cancelled) setResult(r);
          })
        : api<KnowledgeSource[]>("/staff/knowledge/sources").then((r) => {
            if (!cancelled) setSources(r);
          });
    void request
      .catch((e) => {
        if (!cancelled) setError(e.message);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [query, product, offset, view, revision]);
  async function toggle(source: KnowledgeSource) {
    setBusy(source.source_id);
    setError("");
    try {
      await api(
        `/staff/knowledge/sources/${source.source_id}/state`,
        {
          state: source.state === "published" ? "revoked" : "published",
          reason: "Изменено администратором в разделе базы знаний",
        },
        session.csrf,
      );
      setRevision((r) => r + 1);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }
  return (
    <section className="data-workspace">
      <div className="data-intro">
        <div>
          <div className="eyebrow">ОТВЕТЫ С ОПОРОЙ НА ИСТОЧНИКИ</div>
          <h2>База знаний</h2>
          <p>Инструкции разделены по продуктам и аудитории.</p>
        </div>
        <BookOpen size={33} className="data-heading-icon" />
      </div>
      <div className="data-tabs">
        <button
          className={view === "search" ? "active" : ""}
          onClick={() => setView("search")}
        >
          <Search size={16} />
          Поиск по знаниям
        </button>
        <button
          className={view === "sources" ? "active" : ""}
          onClick={() => setView("sources")}
        >
          <FileText size={16} />
          Источники и применимость
        </button>
      </div>
      <ErrorNote message={error} />
      {view === "search" ? (
        <>
          <div className="data-toolbar">
            <label className="data-search">
              <Search size={19} />
              <input
                aria-label="Поиск базы знаний"
                placeholder="Например: скидка, оплата, ключи, продление"
                value={q}
                onChange={(e) => setQ(e.target.value)}
              />
            </label>
            <label className="knowledge-scope">
              Область
              <select
                aria-label="Область знаний"
                value={product}
                onChange={(e) => setProduct(e.target.value)}
              >
                {Object.entries(products).map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
                <option value="all">Все области · обзор</option>
              </select>
            </label>
          </div>
          <div className="knowledge-explanation">
            <ShieldCheck size={16} />
            {product === "all"
              ? "Обзор всех источников. Правила одного продукта не применяются автоматически к другому."
              : `Показываем только сведения для области «${products[product]}». Отозванные источники исключены.`}
          </div>
          {loading && <div className="data-loading">Ищем фрагменты…</div>}
          {result && !result.version ? (
            <Empty kind="knowledge" />
          ) : (
            result && (
              <>
                <Pager
                  total={result.total}
                  offset={offset}
                  onPage={setOffset}
                />
                <div className="knowledge-results">
                  {result.items.map((chunk) => (
                    <article className="knowledge-card" key={chunk.chunk_id}>
                      <div className="knowledge-card-top">
                        <span className="scope-badge">
                          {products[chunk.product]}
                        </span>
                        <span>{date(chunk.fetched_at)}</span>
                      </div>
                      <h3>{chunk.heading}</h3>
                      <span className="knowledge-title">{chunk.title}</span>
                      <p
                        className={
                          expanded === chunk.chunk_id
                            ? "knowledge-text expanded"
                            : "knowledge-text"
                        }
                      >
                        {chunk.body}
                      </p>
                      <div className="knowledge-card-bottom">
                        <button
                          onClick={() =>
                            setExpanded(
                              expanded === chunk.chunk_id
                                ? null
                                : chunk.chunk_id,
                            )
                          }
                        >
                          {expanded === chunk.chunk_id
                            ? "Свернуть"
                            : "Читать фрагмент полностью"}
                        </button>
                        <a href={chunk.url} target="_blank" rel="noreferrer">
                          Источник <ArrowUpRight size={14} />
                        </a>
                      </div>
                      <div className="knowledge-citation">
                        {chunk.version.slice(0, 8)} /{" "}
                        {chunk.chunk_id.slice(0, 10)} ·{" "}
                        {chunk.audience === "buyer"
                          ? "Покупатели Store"
                          : "Пользователи продукта"}
                      </div>
                    </article>
                  ))}
                </div>
                {!result.items.length && !loading && (
                  <div className="data-empty small">
                    <BookOpen size={30} />
                    <h3>В этой области ответа не найдено</h3>
                    <p>
                      Попробуйте ключевые слова или выберите подходящий продукт.
                    </p>
                  </div>
                )}
                <Pager
                  total={result.total}
                  offset={offset}
                  onPage={setOffset}
                />
              </>
            )
          )}
        </>
      ) : (
        <div className="knowledge-source-list">
          {sources.map((source) => {
            const broken = source.links.filter(
              (l) => l.status === "invalid" || l.status === "anchor_unverified",
            ).length;
            return (
              <article
                key={source.source_id}
                className={`knowledge-source ${source.state === "revoked" ? "revoked" : ""}`}
              >
                <FileText size={22} />
                <div className="knowledge-source-main">
                  <span className="scope-badge">
                    {products[source.product]}
                  </span>
                  <h3>{source.title}</h3>
                  <a href={source.url} target="_blank" rel="noreferrer">
                    {source.url.replace("https://", "")}{" "}
                    <ArrowUpRight size={12} />
                  </a>
                  <p>
                    Получено {date(source.fetched_at)} ·{" "}
                    {source.state === "published"
                      ? "Доступен для поиска"
                      : "Исключён из поиска"}
                    {broken ? ` · Замечаний к ссылкам: ${broken}` : ""}
                  </p>
                </div>
                {session.user.role === "admin" && (
                  <button
                    className="button secondary compact"
                    disabled={busy === source.source_id}
                    onClick={() => void toggle(source)}
                  >
                    {source.state === "published"
                      ? "Исключить из поиска"
                      : "Вернуть в поиск"}
                  </button>
                )}
              </article>
            );
          })}
          {!sources.length && !loading && <Empty kind="knowledge" />}
        </div>
      )}
    </section>
  );
}

function ImportsPanel({ session }: { session: StaffSession }) {
  const [data, setData] = useState<Imports | null>(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState<string | null>(null);
  const admin = session.user.role === "admin";
  async function refresh() {
    try {
      setData(await api<Imports>("/staff/imports"));
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => {
    void refresh();
    const timer = setInterval(() => void refresh(), 3000);
    return () => clearInterval(timer);
  }, []);
  async function perform(key: string, path: string, body: unknown = {}) {
    setBusy(key);
    setError("");
    try {
      await api(path, body, session.csrf);
      await refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }
  return (
    <section className="data-workspace">
      <div className="data-intro">
        <div>
          <div className="eyebrow">ВЕРСИИ И КАЧЕСТВО ДАННЫХ</div>
          <h2>Импорты</h2>
          <p>
            Новый снимок заменяет рабочую версию только после успешной проверки.
          </p>
        </div>
        <button className="button secondary" onClick={() => void refresh()}>
          <RefreshCw size={15} /> Обновить
        </button>
      </div>
      <ErrorNote message={error} />
      <DataUpdates session={session} />
      <div className="import-sources">
        {["catalog", "knowledge"].map((kind) => {
          const source = data?.sources[kind],
            running = data?.runs.some(
              (r) =>
                r.kind === kind && ["running", "queued"].includes(r.status),
            );
          return (
            <article className="import-source" key={kind}>
              <div className="import-source-icon">
                {kind === "catalog" ? (
                  <Package size={27} />
                ) : (
                  <BookOpen size={27} />
                )}
              </div>
              <h3>{kind === "catalog" ? "Каталог товаров" : "База знаний"}</h3>
              <p>{source?.label ?? "Снимок пока не подготовлен"}</p>
              {source && (
                <div className="source-file-info">
                  <span>
                    {(source.bytes / 1024 / 1024).toFixed(1)} МБ
                    {source.articles ? ` · ${source.articles} статья` : ""}
                  </span>
                  <code>SHA-256 {source.sha256.slice(0, 16)}…</code>
                </div>
              )}
              <button
                className="button primary"
                disabled={!source || !admin || busy === kind || running}
                onClick={() => void perform(kind, `/staff/imports/${kind}`)}
              >
                <Download size={15} />
                {running
                  ? "Импорт выполняется"
                  : admin
                    ? "Загрузить снимок"
                    : "Загрузка доступна администратору"}
              </button>
              <span className="import-note">
                Повтор того же снимка не создаёт дублей
              </span>
            </article>
          );
        })}
      </div>
      <div className="import-history-heading">
        <h3>История версий</h3>
        <span>Статус обновляется каждые 3 секунды</span>
      </div>
      <div className="import-history">
        {data?.runs.map((run) => (
          <article className="import-run" key={run.id}>
            <div className="import-run-heading">
              <span className={`import-state ${run.status}`}>
                {run.status === "succeeded" ? (
                  <CheckCircle2 size={16} />
                ) : (
                  <Clock3 size={16} />
                )}{" "}
                {states[run.status]}
              </span>
              {run.active && (
                <span className="active-version">Рабочая версия</span>
              )}
              <span className="import-date">{date(run.requested_at)}</span>
            </div>
            <h3>
              {run.kind === "catalog" ? "Каталог" : "База знаний"}{" "}
              <code>{run.id.slice(0, 8)}</code>
            </h3>
            <p>
              {run.status === "running"
                ? `Обработано: ${run.progress.toLocaleString("ru-RU")}`
                : run.status === "succeeded"
                  ? `${Number(run.stats.offers ?? run.stats.documents ?? 0).toLocaleString("ru-RU")} ${run.kind === "catalog" ? "предложений" : "документов"} · ${run.stats.elapsed_seconds} с`
                  : (run.error_message ?? "Ожидает свободного обработчика")}
            </p>
            {run.error_code && (
              <div className="import-error-code">Причина: {run.error_code}</div>
            )}
            <details>
              <summary>Диагностика снимка</summary>
              <dl>
                {Object.entries(run.stats).map(([key, value]) => (
                  <div key={key}>
                    <dt>{key}</dt>
                    <dd>{String(value)}</dd>
                  </div>
                ))}
                <div>
                  <dt>SHA-256</dt>
                  <dd>{run.source_sha256}</dd>
                </div>
              </dl>
            </details>
            {admin && (
              <div className="import-run-actions">
                {run.status === "failed" && (
                  <button
                    className="button secondary compact"
                    disabled={busy === run.id}
                    onClick={() =>
                      void perform(
                        run.id,
                        `/staff/imports/runs/${run.id}/retry`,
                      )
                    }
                  >
                    Повторить
                  </button>
                )}
                {run.status === "succeeded" && !run.active && (
                  <button
                    className="button secondary compact"
                    disabled={busy === run.id}
                    onClick={() =>
                      void perform(
                        run.id,
                        `/staff/imports/runs/${run.id}/activate`,
                        {
                          expected_active:
                            data.runs.find(
                              (r) => r.kind === run.kind && r.active,
                            )?.id ?? null,
                        },
                      )
                    }
                  >
                    Сделать рабочей
                  </button>
                )}
              </div>
            )}
          </article>
        ))}
      </div>
      {!data?.runs.length && (
        <div className="data-empty small">
          <Database size={30} />
          <h3>Импортов пока нет</h3>
          <p>Выберите подготовленный локальный снимок выше.</p>
        </div>
      )}
    </section>
  );
}
