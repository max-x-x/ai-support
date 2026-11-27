import { useEffect, useState } from "react";
import { Save, LockKeyhole } from "lucide-react";
import { api, type StaffSession } from "../api";
import { ErrorNote } from "../components/ui";
type Settings = {
  tone: "friendly" | "formal";
  detail: "concise" | "expanded";
  clarify_limit: number;
  greeting: string;
};
type Version = {
  revision: number;
  settings: Settings;
  prompt: string;
  created_at: string;
  author?: string | null;
};
export function AgentSettings({ session }: { session: StaffSession }) {
  const [data, setData] = useState<{
      active: Version;
      history: Version[];
    } | null>(null),
    [form, setForm] = useState<Settings | null>(null),
    [error, setError] = useState(""),
    [saved, setSaved] = useState(""),
    [busy, setBusy] = useState(false);
  const editable = session.user.role === "admin";
  async function load() {
    setError("");
    try {
      const d = await api<typeof data>("/staff/agent/profile");
      setData(d);
      setForm(d!.active.settings);
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => {
    void load();
  }, []);
  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!data || !form) return;
    setBusy(true);
    setError("");
    setSaved("");
    try {
      await api(
        "/staff/agent/profile",
        { expected_revision: data.active.revision, settings: form },
        session.csrf,
      );
      await load();
      setSaved("Новая версия сохранена. Применится к следующим сообщениям.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="workspace-section">
      <div className="section-intro">
        <div>
          <span className="eyebrow">ПОСЛЕДОВАТЕЛЬНОЕ ОБЩЕНИЕ</span>
          <h2>Как отвечает агент</h2>
          <p>
            Настройте тон и подробность. Каждое изменение сохраняется отдельной
            версией.
          </p>
        </div>
      </div>
      <ErrorNote message={error} />
      {saved && (
        <p className="success-note" role="status">
          {saved}
        </p>
      )}
      {form && data ? (
        <form className="settings-card" onSubmit={save}>
          <div className="card-heading">
            <h3>Общение с клиентом</h3>
            <span className="state-pill">Версия {data.active.revision}</span>
          </div>
          <fieldset disabled={!editable || busy}>
            <div className="form-grid">
              <label>
                Тон общения
                <select
                  value={form.tone}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      tone: e.target.value as Settings["tone"],
                    })
                  }
                >
                  <option value="friendly">Доброжелательный</option>
                  <option value="formal">Деловой</option>
                </select>
              </label>
              <label>
                Подробность
                <select
                  value={form.detail}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      detail: e.target.value as Settings["detail"],
                    })
                  }
                >
                  <option value="concise">Кратко и по делу</option>
                  <option value="expanded">Подробнее объяснять выбор</option>
                </select>
              </label>
              <label>
                Уточняющих вопросов за ход
                <select
                  value={form.clarify_limit}
                  onChange={(e) =>
                    setForm({ ...form, clarify_limit: Number(e.target.value) })
                  }
                >
                  <option value={1}>Один</option>
                  <option value={2}>До двух</option>
                </select>
              </label>
              <label className="wide">
                Приветствие в виджете
                <textarea
                  required
                  minLength={10}
                  maxLength={200}
                  rows={3}
                  value={form.greeting}
                  onChange={(e) =>
                    setForm({ ...form, greeting: e.target.value })
                  }
                />
                <small>{form.greeting.length} / 200</small>
              </label>
            </div>
          </fieldset>
          <div className="prompt-preview">
            <strong>Действующая инструкция общения</strong>
            <p>{data.active.prompt}</p>
          </div>
          <div className="form-actions">
            {editable ? (
              <button className="button primary" disabled={busy}>
                <Save size={16} />
                Сохранить новую версию
              </button>
            ) : (
              <span>Режим просмотра · изменения доступны администратору</span>
            )}
          </div>
        </form>
      ) : error ? (
        <button className="button secondary" onClick={() => void load()}>
          Повторить загрузку
        </button>
      ) : (
        <p role="status">Загружаем настройки…</p>
      )}
      <article className="protected-policy">
        <LockKeyhole size={22} />
        <div>
          <h3>Правила продукта</h3>
          <p>
            Скидка ровно 5% по согласованию с клиентом. Цены и источники
            проверяет сервер. Статусы реальных заказов — у менеджера. Эти
            правила не изменяются настройками общения.
          </p>
        </div>
      </article>
      <details className="version-history">
        <summary>История версий</summary>
        {data?.history.map((v) => (
          <p key={v.revision}>
            <strong>
              Версия {v.revision} ·{" "}
              {v.settings.tone === "friendly"
                ? "Доброжелательно"
                : "Деловой тон"}
            </strong>
            <span>
              {v.author ?? "Начальная конфигурация"} ·{" "}
              {new Date(v.created_at).toLocaleString("ru-RU")}
            </span>
          </p>
        ))}
      </details>
    </section>
  );
}
