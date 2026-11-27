import { useState } from "react";
import type { FormEvent } from "react";
import {
  ArrowLeft,
  ArrowRight,
  MessagesSquare,
  ShieldCheck,
} from "lucide-react";
import { api } from "../api";
import type { StaffSession } from "../api";
import { ErrorNote, Logo } from "../components/ui";

export function Login({ onLogin }: { onLogin: (s: StaffSession) => void }) {
  const [email, setEmail] = useState(""),
    [password, setPassword] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      onLogin(await api<StaffSession>("/staff/login", { email, password }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="login-page">
      <div className="login-story">
        <Logo white />
        <div>
          <span className="eyebrow">КОМАНДА ПОДДЕРЖКИ</span>
          <h1>
            Хороший сервис
            <br />
            начинается
            <br />с разговора.
          </h1>
          <p>Все обращения, история и работа команды — в одном пространстве.</p>
        </div>
        <span>Софтлайн Решения · Support workspace</span>
      </div>
      <main className="login-main">
        <a className="back-link" href="/">
          <ArrowLeft size={16} /> На демосайт
        </a>
        <form onSubmit={submit} className="login-form">
          <span className="login-icon">
            <MessagesSquare size={29} />
          </span>
          <h2>Рады видеть вас</h2>
          <p>Войдите в кабинет команды поддержки</p>
          <ErrorNote message={error} />
          <label>
            Рабочая почта
            <input
              autoComplete="username"
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="name@company.ru"
            />
          </label>
          <label>
            Пароль
            <input
              autoComplete="current-password"
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Введите пароль"
            />
          </label>
          <button className="button primary large" disabled={busy}>
            {busy ? "Входим…" : "Войти в кабинет"}
            <ArrowRight size={18} />
          </button>
          <div className="login-foot">
            <ShieldCheck size={16} /> Доступ только для команды поддержки
          </div>
        </form>
        <span className="login-bottom">Локальный демонстрационный стенд</span>
      </main>
    </div>
  );
}
