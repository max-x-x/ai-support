export type Message = {
  id: string;
  seq: number;
  author_role: "customer" | "manager" | "assistant" | "system";
  author_label: string;
  body: string;
  created_at: string;
  evidence?: {
    ref: string;
    title: string;
    url: string | null;
    product?: string;
  }[];
  presentation?: { offers?: ProductCard[]; quote?: QuoteCard };
};
export type ProductCard = {
  offer_id: string;
  name: string;
  price: string | null;
  price_state: string;
  currency: string | null;
  url: string | null;
  needs_confirmation: boolean;
};
export type QuoteCard = {
  quote_id: string;
  currency: string;
  subtotal: string;
  discount_percent: number;
  discount_amount: string;
  total: string;
  needs_confirmation: boolean;
  notice: string;
  lines: {
    offer_id: string;
    name: string;
    quantity: number;
    unit_price: string;
    url: string | null;
  }[];
};
export type Conversation = {
  outcome?: {
    outcome: "resolved" | "not_resolved";
    actor_kind: "customer" | "staff";
    created_at: string;
  } | null;
  id: string;
  customer_name: string;
  subject: string;
  status: "bot_active" | "waiting_for_manager" | "manager_active" | "closed";
  owner_id: string | null;
  owner_name: string | null;
  owner_epoch: number;
  revision: number;
  created_at: string;
  updated_at: string;
  channel: string;
  site_id?: string;
  site_name?: string;
  embedding_origin?: string | null;
  selected_offers?: {
    offer_id: string;
    name: string;
    url: string | null;
    message_id: string;
  }[];
  messages: Message[];
  last_message?: string;
  agent_available?: boolean;
  agent_busy?: boolean;
  agent_mode?: "fixture" | "polza";
  handoff_reason?: string | null;
  discount_requested?: boolean;
  requirements?: Record<
    string,
    { value: string; evidence_text: string; seq: number }
  >;
};
export type User = {
  id: string;
  email: string;
  display_name: string;
  role: "admin" | "manager";
};
export type StaffSession = { csrf: string; user: User; cursor: number };
export type ClientSession = {
  csrf: string;
  conversation: Conversation;
  cursor: number;
  greeting?: string;
};
export type Overview = {
  waiting: number;
  active: number;
  closed: number;
  pending: number;
  failed: number;
  worker_healthy: boolean;
  unknown_costs: number;
  failed_updates: number;
  customer_resolved: number;
};

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}
export async function api<T>(
  path: string,
  body?: unknown,
  csrf?: string,
): Promise<T> {
  const response = await fetch("/api" + path, {
    method: body === undefined ? "GET" : "POST",
    credentials: "same-origin",
    headers:
      body === undefined
        ? {}
        : { "Content-Type": "application/json", "X-CSRF-Token": csrf ?? "" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await response.json().catch(() => null);
  if (!response.ok)
    throw new ApiError(
      response.status,
      data?.detail?.message ??
        (response.status === 429
          ? "Слишком много запросов. Попробуйте немного позже."
          : "Не удалось выполнить действие. Попробуйте ещё раз."),
    );
  return data as T;
}
export const statusText = {
  bot_active: "Отвечает ИИ",
  waiting_for_manager: "Ожидает менеджера",
  manager_active: "В работе",
  closed: "Завершён",
};
export const shortTime = (date: string) =>
  new Date(date).toLocaleTimeString("ru-RU", {
    hour: "2-digit",
    minute: "2-digit",
  });

let bootstrap: Promise<ClientSession> | null = null;
export function clientBootstrap() {
  // Coalesce StrictMode's initial effects into one anonymous session creation.
  return (
    bootstrap ??
    (bootstrap = api<ClientSession>("/client/session").finally(() => {
      bootstrap = null;
    }))
  );
}

export type Subscription = (
  cursor: number,
  onUpdate: () => void,
  onExpired: () => void,
  onConnection: (connected: boolean) => void,
) => () => void;
export type ClientTransport = {
  request: typeof api;
  download: (path: string) => Promise<Blob>;
  bootstrap: () => Promise<ClientSession>;
  subscribe?: Subscription;
};
export const webTransport: ClientTransport = {
  request: api,
  download: async (path) => {
    const response = await fetch("/api" + path, { credentials: "same-origin" });
    if (!response.ok)
      throw new ApiError(
        response.status,
        "Документ недоступен. Обновите страницу и повторите действие.",
      );
    return response.blob();
  },
  bootstrap: clientBootstrap,
};
