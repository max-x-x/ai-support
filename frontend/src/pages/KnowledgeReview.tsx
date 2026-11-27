import { useEffect, useState } from "react";
import { ClipboardCheck, RefreshCw, Save, Check, Ban } from "lucide-react";
import { api, type StaffSession } from "../api";
import { ErrorNote } from "../components/ui";
type Candidate = {
  id: string;
  conversation_id: string;
  message_id: string;
  author_id: string;
  author: string;
  question: string;
  answer: string;
  product: string;
  audience: string;
  state: string;
  revision: number;
  updated_at: string;
};
export function KnowledgeReview({ session }: { session: StaffSession }) {
  const [items, setItems] = useState<Candidate[]>([]),
    [chosen, setChosen] = useState<Candidate | null>(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [loaded, setLoaded] = useState(false),
    [privacy, setPrivacy] = useState(false),
    [general, setGeneral] = useState(false),
    [versions, setVersions] = useState<
      { revision: number; action: string; author: string; created_at: string }[]
    >([]);
  const admin = session.user.role === "admin";
  async function load() {
    const rows = await api<Candidate[]>("/staff/knowledge/review");
    setItems(rows);
    setLoaded(true);
    return rows;
  }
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
  useEffect(() => {
    void run(async () => {
      await load();
    });
  }, []);
  useEffect(() => {
    setPrivacy(false);
    setGeneral(false);
    setVersions([]);
  }, [chosen?.id, chosen?.revision]);
  async function action(kind: "edit" | "publish" | "revoke") {
    if (!chosen) return;
    const data =
      kind === "edit"
        ? {
            expected_revision: chosen.revision,
            question: chosen.question,
            answer: chosen.answer,
            product: chosen.product,
            audience: chosen.audience,
          }
        : {
            expected_revision: chosen.revision,
            privacy_reviewed: privacy,
            general_knowledge: general,
          };
    const row = await api<Candidate>(
      `/staff/knowledge/review/${chosen.id}/${kind}`,
      data,
      session.csrf,
    );
    const list = await load();
    setChosen(list.find((r) => r.id === row.id) ?? row);
  }
  const editable =
    chosen &&
    (admin || chosen.author_id === session.user.id) &&
    chosen.state !== "published";
  return (
    <section className="workspace-section review-section">
      <div className="section-intro">
        <div>
          <span className="eyebrow">ОТ ОТВЕТА К ОБЩЕМУ ЗНАНИЮ</span>
          <h2>Одобрение знаний</h2>
          <p>
            После ответа менеджера появляется черновик. Только проверенный и
            одобренный материал доступен агенту.
          </p>
        </div>
        <button
          className="button secondary"
          disabled={busy}
          onClick={() =>
            void run(async () => {
              await load();
            })
          }
        >
          <RefreshCw size={16} />
          Обновить
        </button>
      </div>
      <ErrorNote message={error} />
      <div className="review-grid">
        <div className="review-queue">
          {!items.length && (
            <p className="muted-copy">
              {loaded
                ? "Пока нет кандидатов. Ответьте клиенту в диалоге, чтобы подготовить новое знание."
                : error
                  ? "Повторите загрузку кнопкой «Обновить»."
                  : "Загружаем кандидатов…"}
            </p>
          )}
          {items.map((k) => (
            <button
              key={k.id}
              className={chosen?.id === k.id ? "selected" : ""}
              onClick={() => {
                setChosen({ ...k });
                setError("");
              }}
            >
              <span
                className={`state-pill ${k.state === "published" ? "ready" : ""}`}
              >
                {
                  (
                    {
                      draft: "Черновик",
                      published: "Опубликован",
                      revoked: "Отозван",
                    } as Record<string, string>
                  )[k.state]
                }
              </span>
              <strong>{k.question}</strong>
              <small>
                {k.author} · версия {k.revision}
              </small>
            </button>
          ))}
        </div>
        {chosen ? (
          <div className="settings-card review-editor">
            <div className="card-heading">
              <h3>
                <ClipboardCheck size={18} /> Проверка материала
              </h3>
              <span className="state-pill">Версия {chosen.revision}</span>
            </div>
            <p className="muted-copy">
              Автоматическая маскировка убирает типовые контакты и реквизиты, но
              может пропустить имена и индивидуальные сведения. Проверьте текст
              вручную. Цены и персональные условия сделки не публикуются как
              общие правила.
            </p>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void run(() => action("edit"));
              }}
            >
              <fieldset
                disabled={
                  busy ||
                  (!editable && !(admin && chosen.state === "published"))
                }
              >
                <div className="form-grid">
                  <label className="wide">
                    Вопрос
                    <input
                      required
                      minLength={10}
                      maxLength={300}
                      value={chosen.question}
                      onChange={(e) =>
                        setChosen({ ...chosen, question: e.target.value })
                      }
                    />
                  </label>
                  <label className="wide">
                    Общий ответ
                    <textarea
                      required
                      minLength={20}
                      maxLength={3000}
                      rows={9}
                      value={chosen.answer}
                      onChange={(e) =>
                        setChosen({ ...chosen, answer: e.target.value })
                      }
                    />
                  </label>
                  <label>
                    Продукт
                    <select
                      value={chosen.product}
                      onChange={(e) =>
                        setChosen({ ...chosen, product: e.target.value })
                      }
                    >
                      <option value="store">Магазин Store</option>
                      <option value="lk">Личный кабинет</option>
                      <option value="id">Softline ID</option>
                    </select>
                  </label>
                  <label>
                    Аудитория
                    <select
                      value={chosen.audience}
                      onChange={(e) =>
                        setChosen({ ...chosen, audience: e.target.value })
                      }
                    >
                      <option value="buyer">Покупатель</option>
                      <option value="customer">Клиент</option>
                      <option value="org_admin">
                        Администратор организации
                      </option>
                    </select>
                  </label>
                </div>
                <div className="form-actions">
                  <button className="button secondary">
                    <Save size={16} />
                    {chosen.state === "published"
                      ? "Сохранить черновик и снять с публикации"
                      : "Сохранить черновик"}
                  </button>
                </div>
              </fieldset>
            </form>
            {admin && (
              <div className="review-decision">
                <p className="muted-copy">
                  Сначала сохраните редактуру. Одобрение применяется к
                  сохранённой версии.
                </p>
                <label className="document-check">
                  <input
                    type="checkbox"
                    checked={privacy}
                    onChange={(e) => setPrivacy(e.target.checked)}
                  />
                  Проверено: нет имён, контактов, реквизитов и данных клиента
                </label>
                <label className="document-check">
                  <input
                    type="checkbox"
                    checked={general}
                    onChange={(e) => setGeneral(e.target.checked)}
                  />
                  Ответ применим к выбранным продукту и аудитории; нет
                  индивидуальных цен, сроков и обещаний
                </label>
                <div className="form-actions">
                  <button
                    className="button primary"
                    disabled={
                      busy ||
                      chosen.state !== "draft" ||
                      !privacy ||
                      !general ||
                      JSON.stringify(items.find((i) => i.id === chosen.id)) !==
                        JSON.stringify(chosen)
                    }
                    onClick={() => void run(() => action("publish"))}
                  >
                    <Check size={16} />
                    Одобрить и опубликовать
                  </button>
                  <button
                    className="button secondary"
                    disabled={busy || chosen.state !== "published"}
                    onClick={() => void run(() => action("revoke"))}
                  >
                    <Ban size={16} />
                    Отозвать
                  </button>
                </div>
              </div>
            )}
            <button
              className="text-button"
              onClick={() =>
                void run(async () => {
                  setVersions(
                    await api(`/staff/knowledge/review/${chosen.id}/history`),
                  );
                })
              }
            >
              История изменений
            </button>
            {versions.map((v) => (
              <p className="muted-copy" key={v.revision}>
                Версия {v.revision} ·{" "}
                {(
                  {
                    created: "Создан",
                    edited: "Отредактирован",
                    published: "Опубликован",
                    revoked: "Отозван",
                  } as Record<string, string>
                )[v.action] ?? v.action}{" "}
                · {v.author} · {new Date(v.created_at).toLocaleString("ru-RU")}
              </p>
            ))}
          </div>
        ) : (
          <div className="review-placeholder">
            <ClipboardCheck size={38} />
            <h3>Выберите кандидат</h3>
            <p>Черновики скрыты от поиска и ответов агента.</p>
          </div>
        )}
      </div>
    </section>
  );
}
