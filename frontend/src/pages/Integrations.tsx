import { useEffect, useState } from "react";
import {
  Globe,
  Plus,
  Copy,
  Check,
  ArrowUpRight,
  Plug,
  Save,
} from "lucide-react";
import { api, type StaffSession } from "../api";
import { ErrorNote } from "../components/ui";

type Site = {
  id: string;
  name: string;
  origins: string[];
  enabled: boolean;
  revision: number;
  sessions: number;
};
type Data = {
  sites: Site[];
  versions: {
    site_id: string;
    revision: number;
    created_at: string;
    author: string | null;
  }[];
};
const blank: Site = {
  id: "",
  name: "",
  origins: [],
  enabled: true,
  revision: 0,
  sessions: 0,
};
export function Integrations({ session }: { session: StaffSession }) {
  const [data, setData] = useState<Data | null>(null),
    [error, setError] = useState(""),
    [editing, setEditing] = useState<Site | null>(null),
    [origins, setOrigins] = useState(""),
    [busy, setBusy] = useState(false),
    [copied, setCopied] = useState("");
  const editable = session.user.role === "admin";
  async function refresh() {
    setError("");
    try {
      setData(await api<Data>("/staff/integrations"));
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => {
    void refresh();
  }, []);
  function edit(s: Site) {
    setEditing({ ...s });
    setOrigins(s.origins.join("\n"));
    setError("");
  }
  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!editing) return;
    setBusy(true);
    setError("");
    try {
      await api(
        "/staff/integrations/sites",
        {
          id: editing.id,
          name: editing.name,
          origins: origins
            .split("\n")
            .map((s) => s.trim())
            .filter(Boolean),
          enabled: editing.enabled,
          expected_revision: editing.revision,
        },
        session.csrf,
      );
      setEditing(null);
      await refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  function snippet(site: Site) {
    return `<script src="${location.origin}/widget.js" data-site-id="${site.id}" defer></script>`;
  }
  return (
    <section className="workspace-section">
      <div className="section-intro">
        <div>
          <span className="eyebrow">ОДНА КОМАНДА · НЕСКОЛЬКО САЙТОВ</span>
          <h2>Точки связи с клиентом</h2>
          <p>
            Подключите чат одной строкой. Переписка попадёт в общую очередь с
            отметкой сайта.
          </p>
        </div>
        {editable && (
          <button className="button primary" onClick={() => edit(blank)}>
            <Plus size={17} />
            Добавить сайт
          </button>
        )}
      </div>
      <ErrorNote message={error} />
      {editing && (
        <form
          className="settings-card"
          onSubmit={save}
          aria-label="Настройки сайта"
        >
          <h3>{editing.revision ? "Изменить сайт" : "Новый сайт"}</h3>
          <div className="form-grid">
            <label>
              Публичный site_id
              <input
                required
                pattern="[a-z0-9][a-z0-9-]{2,63}"
                disabled={!!editing.revision}
                value={editing.id}
                onChange={(e) => setEditing({ ...editing, id: e.target.value })}
              />
            </label>
            <label>
              Название сайта
              <input
                required
                minLength={2}
                maxLength={80}
                value={editing.name}
                onChange={(e) =>
                  setEditing({ ...editing, name: e.target.value })
                }
              />
            </label>
            <label className="wide">
              Разрешённые адреса
              <textarea
                required
                rows={3}
                placeholder="http://localhost:21882"
                value={origins}
                onChange={(e) => setOrigins(e.target.value)}
              />
              <small>
                Один origin на строку, без пути. В этой фазе — только localhost
                и 127.0.0.1.
              </small>
            </label>
            <label className="check-field">
              <input
                type="checkbox"
                checked={editing.enabled}
                onChange={(e) =>
                  setEditing({ ...editing, enabled: e.target.checked })
                }
              />
              Чат включён на этом сайте
            </label>
          </div>
          <div className="form-actions">
            <button
              type="button"
              className="button secondary"
              onClick={() => setEditing(null)}
            >
              Отмена
            </button>
            <button className="button primary" disabled={busy}>
              <Save size={16} />
              Сохранить версию
            </button>
          </div>
        </form>
      )}
      {!data ? (
        error ? (
          <button className="button secondary" onClick={() => void refresh()}>
            Повторить загрузку
          </button>
        ) : (
          <p role="status">Загружаем подключения…</p>
        )
      ) : (
        <div className="integration-grid">
          {data.sites.map((site) => (
            <article className="integration-card" key={site.id}>
              <div className="integration-top">
                <span className="section-icon">
                  <Globe size={22} />
                </span>
                <span className={`state-pill ${site.enabled ? "ready" : ""}`}>
                  {site.enabled ? "Подключён" : "Отключён"}
                </span>
              </div>
              <h3>{site.name}</h3>
              <p>{site.origins.join(" · ")}</p>
              <div className="integration-meta">
                {site.sessions} сессий · версия {site.revision}
              </div>
              <label>
                Код подключения
                <textarea
                  readOnly
                  rows={3}
                  value={snippet(site)}
                  aria-label={`Код подключения ${site.id}`}
                />
              </label>
              <div className="card-actions">
                <button
                  className="text-button"
                  onClick={async () => {
                    try {
                      await navigator.clipboard.writeText(snippet(site));
                      setCopied(site.id);
                    } catch {
                      setError(
                        "Выделите и скопируйте код из поля подключения.",
                      );
                    }
                  }}
                >
                  {copied === site.id ? (
                    <Check size={16} />
                  ) : (
                    <Copy size={16} />
                  )}
                  Копировать
                </button>
                {editable && (
                  <button className="text-button" onClick={() => edit(site)}>
                    Настроить
                  </button>
                )}
              </div>
            </article>
          ))}
        </div>
      )}
      <div className="local-demos">
        <h3>Проверить на двух сайтах</h3>
        <a
          href="http://127.0.0.1:21882/sites/store.html"
          target="_blank"
          rel="noreferrer"
        >
          Витрина Softline <ArrowUpRight size={16} />
        </a>
        <a
          href="http://localhost:21882/sites/partner.html"
          target="_blank"
          rel="noreferrer"
        >
          Партнёрский сайт <ArrowUpRight size={16} />
        </a>
      </div>
      <h3 className="subheading">Другие каналы</h3>
      <div className="future-channels">
        {["Электронная почта", "Мессенджеры", "Webim"].map((n) => (
          <article key={n}>
            <Plug size={20} />
            <strong>{n}</strong>
            <span>Не подключён</span>
            <p>Возможен отдельный адаптер после согласования.</p>
          </article>
        ))}
      </div>
      <details className="version-history">
        <summary>История настроек сайтов</summary>
        {data?.versions.map((v) => (
          <p key={`${v.site_id}:${v.revision}`}>
            <strong>
              {v.site_id} · v{v.revision}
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
