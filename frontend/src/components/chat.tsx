import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { AgentCards } from "./AgentCards";
import {
  ArrowDown,
  ArrowUp,
  Check,
  CheckCheck,
  Headphones,
  Send,
} from "lucide-react";
import { shortTime } from "../api";
import type { Conversation } from "../api";
import { ErrorNote } from "./ui";

export function History({
  conversation,
  side,
  greeting,
  onSelect,
  children,
}: {
  conversation: Conversation;
  side: "client" | "staff";
  greeting?: string;
  onSelect?: (offer_id: string, selected: boolean) => Promise<void>;
  children?: ReactNode;
}) {
  const scroll = useRef<HTMLDivElement>(null),
    stick = useRef(true);
  const [below, setBelow] = useState(false);
  useEffect(() => {
    const element = scroll.current;
    if (!element) return;
    const observer = new ResizeObserver(() => {
      if (stick.current) element.scrollTop = element.scrollHeight;
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    stick.current = true;
    setBelow(false);
  }, [conversation.id]);
  useEffect(() => {
    if (stick.current)
      scroll.current?.scrollTo({ top: scroll.current.scrollHeight });
    else setBelow(true);
  }, [conversation.messages.length, conversation.id]);
  return (
    <div className="history-wrap">
      <div
        className="history"
        role="log"
        aria-label="История сообщений"
        aria-live="polite"
        aria-relevant="additions"
        tabIndex={0}
        ref={scroll}
        onScroll={() => {
          const e = scroll.current!;
          stick.current = e.scrollHeight - e.scrollTop - e.clientHeight < 80;
          if (stick.current) setBelow(false);
        }}
      >
        <div className="date-divider">
          {new Date(conversation.created_at).toLocaleDateString("ru-RU", {
            day: "numeric",
            month: "long",
          })}
        </div>
        {conversation.messages.length === 0 ? (
          <div className="chat-welcome">
            <span className="welcome-icon">
              <Headphones size={28} />
            </span>
            <h3>Здравствуйте!</h3>
            <p>
              {greeting ??
                "Поможем выбрать продукт, разобраться в лицензиях или уточнить детали заказа."}
            </p>
            <span>Напишите, с чем нужна помощь.</span>
          </div>
        ) : (
          conversation.messages.map((m) => {
            const own =
              (side === "client" && m.author_role === "customer") ||
              (side === "staff" && m.author_role === "manager");
            const cards = (
              <AgentCards
                message={m}
                selected={conversation.selected_offers?.map((o) => o.offer_id)}
                onSelect={onSelect}
                compact={side === "client"}
              />
            );
            return (
              <div key={m.id} className={`message-row ${own ? "own" : ""}`}>
                <div className="bubble">
                  {!(own && side === "client") && (
                    <span className="message-author">{m.author_label}</span>
                  )}
                  <div className="message-text">{m.body}</div>
                  {side === "staff" && cards}
                  <div className="message-time">
                    {shortTime(m.created_at)}{" "}
                    {own && <CheckCheck size={13} aria-label="Сохранено" />}
                  </div>
                </div>
                {side === "client" && cards}
              </div>
            );
          })
        )}
        {conversation.status === "closed" && (
          <div className="system-note">
            <Check size={14} /> Диалог завершён
            {side === "client"
              ? ". Новое сообщение снова откроет обращение."
              : ""}
          </div>
        )}
        {conversation.status === "bot_active" && conversation.agent_busy && (
          <div className="system-note" role="status">
            {conversation.agent_mode === "fixture"
              ? "Выполняется проверочный сценарий…"
              : "ИИ проверяет данные и готовит ответ…"}
          </div>
        )}
        {children}
      </div>
      {below && (
        <button
          className="new-messages"
          onClick={() => {
            stick.current = true;
            scroll.current?.scrollTo({
              top: scroll.current.scrollHeight,
              behavior: "smooth",
            });
            setBelow(false);
          }}
        >
          <ArrowDown size={14} /> Новые сообщения
        </button>
      )}
    </div>
  );
}

export function Composer({
  disabled = false,
  placeholder,
  onSend,
  initial = "",
  compact = false,
}: {
  disabled?: boolean;
  placeholder: string;
  onSend: (text: string, id: string) => Promise<void>;
  initial?: string;
  compact?: boolean;
}) {
  const [text, setText] = useState(initial),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const pending = useRef<{ text: string; id: string } | null>(null);
  useEffect(() => {
    if (initial) setText(initial);
  }, [initial]);
  async function send() {
    if (disabled || busy || !text.trim()) return;
    setBusy(true);
    setError("");
    if (pending.current?.text !== text.trim())
      pending.current = { text: text.trim(), id: crypto.randomUUID() };
    try {
      await onSend(pending.current.text, pending.current.id);
      setText("");
      pending.current = null;
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="composer">
      <ErrorNote message={error} />
      <div className="composer-input">
        <textarea
          aria-label="Сообщение"
          value={text}
          maxLength={4000}
          disabled={disabled || busy}
          rows={compact ? 1 : 2}
          placeholder={placeholder}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (
              e.key === "Enter" &&
              !e.shiftKey &&
              !e.nativeEvent.isComposing
            ) {
              e.preventDefault();
              void send();
            }
          }}
        />
        <button
          className="send-button"
          aria-label="Отправить сообщение"
          disabled={disabled || busy || !text.trim()}
          onClick={() => void send()}
        >
          {compact ? <ArrowUp size={19} /> : <Send size={18} />}
        </button>
      </div>
      {(!compact || busy) && (
        <div className="composer-hint">
          <span>
            {busy
              ? "Сохраняем сообщение…"
              : "Enter — отправить · Shift + Enter — новая строка"}
          </span>
          <span>{text.length ? `${text.length} / 4000` : ""}</span>
        </div>
      )}
    </div>
  );
}
