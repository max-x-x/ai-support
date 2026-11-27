import { useEffect, useRef, useState } from "react";
import { FileText, X, Download, Eye, Plus, Trash2 } from "lucide-react";
import { type Conversation, type ClientTransport, webTransport } from "../api";
import { ErrorNote } from "./ui";
import { money } from "./AgentCards";

type Buyer = { name: string; inn: string; kpp: string; address: string };
type Line = { offer_id: string; quantity: number; name: string };
type Snapshot = {
  catalog_version: string;
  currency: string;
  subtotal: string;
  discount_percent: number;
  discount_amount: string;
  total: string;
  lines: (Line & {
    unit_price: string;
    unit: string;
    license_label: string;
    line_total: string;
  })[];
};
type Document = {
  id: string;
  kind: "proposal" | "invoice";
  buyer: Buyer;
  snapshot: Snapshot;
  confirmed: boolean;
  created_at: string;
};
export function DocumentsPanel({
  conversation: c,
  onClose,
  csrf,
  staff = false,
  canCreate = true,
  transport = webTransport,
}: {
  conversation: Conversation;
  onClose: () => void;
  csrf: string;
  staff?: boolean;
  canCreate?: boolean;
  transport?: ClientTransport;
}) {
  const [lines, setLines] = useState<Line[]>(() =>
      (c.selected_offers ?? []).map((o) => ({ ...o, quantity: 1 })),
    ),
    [buyer, setBuyer] = useState<Buyer>({
      name: "",
      inn: "",
      kpp: "",
      address: "",
    }),
    [discount, setDiscount] = useState(!!c.discount_requested),
    [confirmed, setConfirmed] = useState(false),
    [preview, setPreview] = useState<{
      snapshot: Snapshot;
      preview_hash: string;
    } | null>(null),
    [documents, setDocuments] = useState<Document[]>([]),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [pdf, setPdf] = useState<{ url: string; id: string } | null>(null),
    [query, setQuery] = useState(""),
    [found, setFound] = useState<{ offer_id: string; name: string }[]>([]);
  const panel = useRef<HTMLDivElement>(null),
    basketTouched = useRef(false),
    requestKey = useRef({ body: "", id: crypto.randomUUID() }),
    root = `/${staff ? "staff" : "client"}`;
  const available = new Map<string, { offer_id: string; name: string }>();
  c.messages.forEach((m) =>
    m.presentation?.offers?.forEach((o) => available.set(o.offer_id, o)),
  );
  const formBody = {
    lines: lines.map(({ offer_id, quantity }) => ({ offer_id, quantity })),
    buyer,
    discount,
  };
  const serialized = JSON.stringify(formBody);
  useEffect(() => {
    if (!basketTouched.current)
      setLines((c.selected_offers ?? []).map((o) => ({ ...o, quantity: 1 })));
  }, [c.selected_offers]);
  useEffect(() => {
    setPreview(null);
    setConfirmed(false);
  }, [serialized]);
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    const background: { node: HTMLElement; wasInert: boolean }[] = [];
    let branch = panel.current?.parentElement;
    while (branch?.parentElement) {
      for (const sibling of branch.parentElement.children) {
        if (
          sibling !== branch &&
          sibling instanceof HTMLElement &&
          !sibling.matches("script,style")
        ) {
          background.push({ node: sibling, wasInert: sibling.inert });
          sibling.inert = true;
        }
      }
      branch = branch.parentElement;
    }
    panel.current?.querySelector<HTMLButtonElement>("button")?.focus();
    return () => {
      for (const { node, wasInert } of background) node.inert = wasInert;
      previous?.focus();
    };
  }, []);
  useEffect(
    () => () => {
      if (pdf) URL.revokeObjectURL(pdf.url);
    },
    [pdf],
  );
  function changeLines(next: Line[]) {
    basketTouched.current = true;
    setLines(next);
  }
  async function refresh() {
    setDocuments(
      await transport.request<Document[]>(
        `${root}/conversations/${c.id}/documents`,
      ),
    );
  }
  useEffect(() => {
    void refresh().catch((e) => setError(e.message));
  }, [c.id, c.revision]);
  async function run(work: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function showPdf(d: Document) {
    const blob = await transport.download(`${root}/documents/${d.id}/pdf`);
    setPdf({ url: URL.createObjectURL(blob), id: d.id });
  }
  async function create(kind: "proposal" | "invoice", proposal?: Document) {
    if (!preview) return;
    const body = {
      ...formBody,
      kind,
      preview_hash: preview.preview_hash,
      units_confirmed: true,
      selection_confirmed: true,
      proposal_id: proposal?.id ?? null,
      expected_epoch: staff ? c.owner_epoch : null,
    };
    const key = JSON.stringify(body);
    if (requestKey.current.body !== key)
      requestKey.current = { body: key, id: crypto.randomUUID() };
    await transport.request(
      `${root}/conversations/${c.id}/documents`,
      { ...body, request_id: requestKey.current.id },
      csrf,
    );
    await refresh();
  }
  return (
    <div className={`document-overlay ${staff ? "staff-document" : ""}`}>
      <div
        className="document-panel"
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-label="Документы диалога"
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            e.stopPropagation();
            onClose();
          }
          if (e.key === "Tab") {
            const nodes = panel.current?.querySelectorAll<HTMLElement>(
              "button:not(:disabled),input:not(:disabled),textarea:not(:disabled),a[href],iframe",
            );
            if (!nodes?.length) return;
            const first = nodes[0],
              last = nodes[nodes.length - 1];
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
        <header className="document-heading">
          <div>
            <FileText size={22} />
            <h2>КП и демосчёт</h2>
          </div>
          <button
            className="icon-button"
            aria-label="Закрыть документы"
            onClick={onClose}
          >
            <X size={20} />
          </button>
        </header>
        <div className="document-content">
          <p className="muted-copy">
            Черновики для согласования. Демосчёт не предназначен для оплаты.
          </p>
          <ErrorNote message={error} />
          {canCreate && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void run(async () => {
                  if (discount && !staff && !c.discount_requested)
                    await transport.request(
                      `/client/conversations/${c.id}/discount`,
                      {},
                      csrf,
                    );
                  setPreview(
                    await transport.request(
                      `${root}/conversations/${c.id}/documents/preview`,
                      formBody,
                      csrf,
                    ),
                  );
                });
              }}
            >
              <fieldset disabled={busy}>
                <legend>Выбранные предложения</legend>
                {staff && (
                  <div className="document-search">
                    <label>
                      Поиск товара
                      <input
                        value={query}
                        maxLength={200}
                        onChange={(e) => setQuery(e.target.value)}
                      />
                    </label>
                    <button
                      type="button"
                      className="button secondary"
                      onClick={() =>
                        void run(async () => {
                          const r = await transport.request<{
                            items: typeof found;
                          }>(
                            `/staff/catalog/search?q=${encodeURIComponent(query)}&limit=5`,
                          );
                          setFound(r.items);
                        })
                      }
                    >
                      Найти
                    </button>
                  </div>
                )}
                <div className="document-offers">
                  {[...(staff ? found : available.values())]
                    .filter(
                      (o) => !lines.some((l) => l.offer_id === o.offer_id),
                    )
                    .map((o) => (
                      <button
                        type="button"
                        key={o.offer_id}
                        disabled={lines.length >= 5}
                        onClick={() =>
                          changeLines([...lines, { ...o, quantity: 1 }])
                        }
                      >
                        <Plus size={15} />
                        {o.name}
                      </button>
                    ))}
                </div>
                {!lines.length && (
                  <p className="muted-copy">
                    {staff
                      ? "Найдите предложение в каталоге или используйте выбор клиента."
                      : "Сначала выберите продукт из карточки ответа агента или попросите менеджера подготовить КП."}
                  </p>
                )}
                {lines.map((l, i) => (
                  <div className="document-line" key={l.offer_id}>
                    <strong>{l.name}</strong>
                    <div>
                      <label>
                        Количество лицензий / пакетов
                        <input
                          type="number"
                          required
                          min={1}
                          max={10000}
                          value={l.quantity || ""}
                          onChange={(e) =>
                            changeLines(
                              lines.map((x, j) =>
                                j === i
                                  ? { ...x, quantity: Number(e.target.value) }
                                  : x,
                              ),
                            )
                          }
                        />
                      </label>
                      <button
                        type="button"
                        className="icon-button"
                        aria-label={`Убрать ${l.name}`}
                        onClick={() =>
                          changeLines(lines.filter((_, j) => i !== j))
                        }
                      >
                        <Trash2 size={17} />
                      </button>
                    </div>
                  </div>
                ))}
                <p className="muted-copy">
                  Количество пакетов отличается от числа сотрудников: пакет на
                  50 пользователей может быть одной позицией.
                </p>
              </fieldset>
              <fieldset disabled={busy}>
                <legend>Реквизиты получателя</legend>
                <p className="muted-copy">
                  Заполняются отдельно от переписки. Для демонстрации
                  используйте вымышленные данные.
                </p>
                <button
                  type="button"
                  className="text-button"
                  onClick={() =>
                    setBuyer({
                      name: "ООО «Демо Заказчик»",
                      inn: "0000000000",
                      kpp: "000000000",
                      address: "Демонстрационный город, улица Примерная, 1",
                    })
                  }
                >
                  Заполнить демоданные
                </button>
                <div className="form-grid">
                  {(
                    [
                      ["name", "Наименование получателя"],
                      ["inn", "ИНН"],
                      ["kpp", "КПП"],
                      ["address", "Адрес"],
                    ] as const
                  ).map(([key, label]) => (
                    <label key={key}>
                      {label}
                      <input
                        required={key === "name"}
                        minLength={key === "name" ? 2 : undefined}
                        maxLength={
                          key === "name"
                            ? 140
                            : key === "address"
                              ? 240
                              : key === "inn"
                                ? 12
                                : 9
                        }
                        value={buyer[key]}
                        pattern={
                          key === "inn"
                            ? "([0-9]{10}|[0-9]{12})?"
                            : key === "kpp"
                              ? "[0-9]{9}"
                              : undefined
                        }
                        onChange={(e) =>
                          setBuyer({ ...buyer, [key]: e.target.value })
                        }
                      />
                    </label>
                  ))}
                </div>
              </fieldset>
              <label className="document-check">
                <input
                  type="checkbox"
                  checked={discount}
                  disabled={busy || (staff && !c.discount_requested)}
                  onChange={(e) => setDiscount(e.target.checked)}
                />{" "}
                {staff
                  ? "Скидка 5% по запросу клиента"
                  : "Запрашиваю скидку 5% для этого предложения"}
              </label>
              <button
                className="button secondary"
                disabled={busy || !lines.length}
              >
                Проверить цену и условия
              </button>
            </form>
          )}
          {preview && (
            <section
              className="document-preview"
              aria-label="Предварительный расчёт документа"
            >
              <h3>Проверьте перед созданием</h3>
              {preview.snapshot.lines.map((l) => (
                <div key={l.offer_id}>
                  <strong>{l.name}</strong>
                  <p>
                    {l.license_label} · {l.quantity} {l.unit} ×{" "}
                    {Number(l.unit_price).toLocaleString("ru-RU", {
                      minimumFractionDigits: 2,
                      maximumFractionDigits: 4,
                    })}{" "}
                    {preview.snapshot.currency}
                  </p>
                </div>
              ))}
              <dl>
                <dt>Исходная сумма</dt>
                <dd>
                  {money(preview.snapshot.subtotal, preview.snapshot.currency)}
                </dd>
                <dt>Скидка {preview.snapshot.discount_percent}%</dt>
                <dd>
                  {money(
                    preview.snapshot.discount_amount,
                    preview.snapshot.currency,
                  )}
                </dd>
                <dt>Итого</dt>
                <dd>
                  {money(preview.snapshot.total, preview.snapshot.currency)}
                </dd>
              </dl>
              <p className="muted-copy">
                НДС, поставка и срок действия уточняются. Проверена цена
                локального снимка; наличие и условия в магазине подтвердит
                менеджер.
              </p>
              <label className="document-check">
                <input
                  type="checkbox"
                  checked={confirmed}
                  onChange={(e) => setConfirmed(e.target.checked)}
                />
                Проверены продукт, количество лицензий / пакетов и реквизиты
              </label>
              <button
                className="button primary"
                disabled={busy || !confirmed}
                onClick={() => void run(() => create("proposal"))}
              >
                Создать черновик КП
              </button>
            </section>
          )}
          <section className="document-list">
            <h3>Документы диалога</h3>
            {!documents.length && (
              <p className="muted-copy">
                После согласования выбора здесь появятся документы.
              </p>
            )}
            {documents.map((d) => (
              <article key={d.id}>
                <div>
                  <strong>
                    {d.kind === "proposal" ? "Черновик КП" : "Демосчёт"} ·{" "}
                    {d.id.slice(0, 8)}
                  </strong>
                  <span>
                    {money(d.snapshot.total, d.snapshot.currency)} ·{" "}
                    {new Date(d.created_at).toLocaleDateString("ru-RU")}
                  </span>
                  <small>
                    {d.kind === "proposal"
                      ? d.confirmed
                        ? "Выбор подтверждён клиентом"
                        : "Ожидает подтверждения клиента"
                      : "Не для оплаты"}
                  </small>
                </div>
                <div className="document-actions">
                  <button
                    className="text-button"
                    disabled={busy}
                    onClick={() => void run(() => showPdf(d))}
                  >
                    <Eye size={16} />
                    Открыть PDF
                  </button>
                  {d.kind === "proposal" && !staff && !d.confirmed && (
                    <button
                      className="text-button"
                      disabled={busy}
                      onClick={() =>
                        void run(async () => {
                          await transport.request(
                            `/client/documents/${d.id}/confirm`,
                            { selection_confirmed: true },
                            csrf,
                          );
                          await refresh();
                        })
                      }
                    >
                      Подтверждаю выбор для демосчёта
                    </button>
                  )}
                  {d.kind === "proposal" && d.confirmed && canCreate && (
                    <button
                      className="text-button"
                      disabled={busy}
                      onClick={() =>
                        void run(async () => {
                          const data = {
                            lines: d.snapshot.lines.map((l) => ({
                              offer_id: l.offer_id,
                              quantity: l.quantity,
                            })),
                            buyer: d.buyer,
                            discount: d.snapshot.discount_percent === 5,
                          };
                          const fresh = await transport.request<{
                            snapshot: Snapshot;
                            preview_hash: string;
                          }>(
                            `${root}/conversations/${c.id}/documents/preview`,
                            data,
                            csrf,
                          );
                          const body = {
                            ...data,
                            kind: "invoice",
                            proposal_id: d.id,
                            preview_hash: fresh.preview_hash,
                            units_confirmed: true,
                            selection_confirmed: true,
                            expected_epoch: staff ? c.owner_epoch : null,
                          };
                          const key = JSON.stringify(body);
                          if (requestKey.current.body !== key)
                            requestKey.current = {
                              body: key,
                              id: crypto.randomUUID(),
                            };
                          await transport.request(
                            `${root}/conversations/${c.id}/documents`,
                            { ...body, request_id: requestKey.current.id },
                            csrf,
                          );
                          await refresh();
                        })
                      }
                    >
                      Создать демосчёт
                    </button>
                  )}
                </div>
              </article>
            ))}
          </section>
          {pdf && (
            <section className="pdf-preview">
              <div>
                <h3>Предпросмотр PDF</h3>
                <a
                  className="text-button"
                  href={pdf.url}
                  download={`softline-${pdf.id}.pdf`}
                >
                  <Download size={16} />
                  Скачать PDF
                </a>
                <button className="text-button" onClick={() => setPdf(null)}>
                  Скрыть PDF
                </button>
              </div>
              <iframe src={pdf.url} title="Предпросмотр документа PDF" />
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
