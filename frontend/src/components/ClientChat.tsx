import { useEffect, useRef, useState } from "react";
import {
  BadgePercent,
  FileText,
  Headphones,
  Minus,
  UserRound,
} from "lucide-react";
import { DocumentsPanel } from "./DocumentsPanel";
import { OutcomeControls } from "./OutcomeControls";
import { webTransport, type ClientTransport } from "../api";
import type { ClientSession, Conversation } from "../api";
import { ErrorNote } from "./ui";
import { History, Composer } from "./chat";
import { useEvents } from "../hooks/useEvents";

function chatStatus(
  conversation: Conversation | undefined,
  connected: boolean,
) {
  switch (conversation?.status) {
    case "manager_active":
      return conversation.owner_name
        ? `${conversation.owner_name} в диалоге`
        : "Менеджер в диалоге";
    case "closed":
      return "Обращение завершено";
    case "waiting_for_manager":
      return "На ваше сообщение ответит менеджер";
    case "bot_active":
      if (conversation.agent_mode === "fixture")
        return "Проверочный режим · без вызова модели";
      return connected ? "На связи · ИИ" : "Подключаемся…";
    default:
      return "Подключаемся…";
  }
}

export function ClientChat({
  onClose,
  prefill,
  transport = webTransport,
}: {
  onClose: () => void;
  prefill: string;
  transport?: ClientTransport;
}) {
  const [session, setSession] = useState<ClientSession | null>(null),
    [error, setError] = useState(""),
    [actionBusy, setActionBusy] = useState(false),
    [documentsOpen, setDocumentsOpen] = useState(false);
  const discountId = useRef(crypto.randomUUID());
  const current = useRef(session);
  const region = useRef<HTMLElement>(null);
  current.current = session;
  async function bootstrap() {
    try {
      setSession(await transport.bootstrap());
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }
  async function refresh() {
    const s = current.current;
    if (!s) return;
    try {
      const c = await transport.request<Conversation>(
        `/client/conversations/${s.conversation.id}`,
      );
      setSession((old) =>
        old && c.revision >= old.conversation.revision
          ? { ...old, conversation: c }
          : old,
      );
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => {
    void bootstrap();
  }, [transport]);
  useEffect(() => {
    if (session)
      region.current?.querySelector<HTMLTextAreaElement>("textarea")?.focus();
  }, [session?.conversation.id]);
  const connected = useEvents(
    "client",
    session?.cursor,
    () => void refresh(),
    () =>
      setError(
        "Сессия завершилась. Откройте новый чат на сайте, чтобы продолжить.",
      ),
    transport.subscribe,
  );
  return (
    <section
      ref={region}
      className="client-chat"
      aria-label="Чат с поддержкой"
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          onClose();
        }
      }}
    >
      <header className="chat-header">
        <div className="support-mark">
          <Headphones size={20} aria-hidden="true" />
        </div>
        <div className="chat-heading">
          <strong>Поддержка Softline</strong>
          <span role="status">
            {chatStatus(session?.conversation, connected)}
          </span>
        </div>
        <button
          className="icon-button"
          onClick={onClose}
          aria-label="Закрыть чат"
        >
          <Minus size={18} aria-hidden="true" />
        </button>
      </header>
      <ErrorNote message={error} />
      {session && documentsOpen && (
        <DocumentsPanel
          conversation={session.conversation}
          csrf={session.csrf}
          transport={transport}
          onClose={() => setDocumentsOpen(false)}
        />
      )}
      {!!session?.conversation.selected_offers?.length && (
        <div
          className="selected-strip"
          role="group"
          aria-label="Выбранные предложения"
        >
          <strong>Выбрано</strong>
          {session.conversation.selected_offers.map((o) => (
            <span key={o.offer_id}>{o.name}</span>
          ))}
        </div>
      )}
      {!session ? (
        <div className="loading-state">
          {error ? (
            <button
              className="button secondary"
              onClick={() => void bootstrap()}
            >
              Повторить подключение
            </button>
          ) : (
            "Открываем ваш диалог…"
          )}
        </div>
      ) : (
        <>
          <History
            conversation={session.conversation}
            side="client"
            greeting={session.greeting}
            onSelect={async (offer_id, selected) => {
              try {
                await transport.request(
                  `/client/conversations/${session.conversation.id}/selection`,
                  { offer_id, selected },
                  session.csrf,
                );
                await refresh();
              } catch (e) {
                setError((e as Error).message);
              }
            }}
          >
            <OutcomeControls
              conversation={session.conversation}
              csrf={session.csrf}
              transport={transport}
              onUpdate={() => void refresh()}
            />
          </History>
          <div className="client-chat-controls">
            <div className="client-chat-actions">
              <button
                className="document-launch"
                aria-haspopup="dialog"
                onClick={() => setDocumentsOpen(true)}
              >
                <FileText size={15} aria-hidden="true" />
                КП и демосчёт
              </button>
              {session.conversation.status === "bot_active" && (
                <>
                  <button
                    disabled={actionBusy}
                    onClick={async () => {
                      setActionBusy(true);
                      try {
                        await transport.request(
                          `/client/conversations/${session.conversation.id}/handoff`,
                          {},
                          session.csrf,
                        );
                        await refresh();
                      } catch (e) {
                        setError((e as Error).message);
                      } finally {
                        setActionBusy(false);
                      }
                    }}
                  >
                    <UserRound size={15} aria-hidden="true" />
                    Позвать менеджера
                  </button>
                  {!session.conversation.discount_requested && (
                    <button
                      disabled={actionBusy}
                      onClick={async () => {
                        setActionBusy(true);
                        try {
                          await transport.request(
                            `/client/conversations/${session.conversation.id}/discount`,
                            {},
                            session.csrf,
                          );
                          await transport.request(
                            `/client/conversations/${session.conversation.id}/messages`,
                            {
                              text: "Можно рассчитать выбранное предложение со скидкой 5%?",
                              external_id: discountId.current,
                            },
                            session.csrf,
                          );
                          await refresh();
                        } catch (e) {
                          setError((e as Error).message);
                        } finally {
                          setActionBusy(false);
                        }
                      }}
                    >
                      <BadgePercent size={15} aria-hidden="true" />
                      Запросить скидку 5%
                    </button>
                  )}
                </>
              )}
            </div>
            <Composer
              initial={prefill}
              compact
              placeholder="Напишите сообщение…"
              onSend={async (text, id) => {
                await transport.request(
                  `/client/conversations/${session.conversation.id}/messages`,
                  { text, external_id: id },
                  session.csrf,
                );
                await refresh();
              }}
            />
          </div>
        </>
      )}
    </section>
  );
}
