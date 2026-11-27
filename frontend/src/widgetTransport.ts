import {
  ApiError,
  type ClientSession,
  type ClientTransport,
  type Subscription,
} from "./api";

export function widgetTransport(
  token: string,
  site: string,
  origin: string,
  onInvalidated: () => void,
): ClientTransport {
  let invalidated = false;
  function invalidate() {
    if (!invalidated) {
      invalidated = true;
      onInvalidated();
    }
  }
  const headers = {
    Authorization: `Bearer ${token}`,
    "X-Widget-Site": site,
    "X-Widget-Origin": origin,
  };
  const request: ClientTransport["request"] = async <T>(
    path: string,
    body?: unknown,
  ): Promise<T> => {
    if (!path.startsWith("/client/"))
      throw new Error("Недопустимый маршрут виджета");
    const response = await fetch("/api/widget/" + path.slice(8), {
      method: body === undefined ? "GET" : "POST",
      credentials: "omit",
      headers: {
        ...headers,
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const data = await response.json().catch(() => null);
    if (response.status === 401) invalidate();
    if (!response.ok)
      throw new ApiError(
        response.status,
        data?.detail?.message ??
          "Не удалось связаться с поддержкой. Повторите действие.",
      );
    return data as T;
  };
  const subscribe: Subscription = (initial, update, expired, connection) => {
    const controller = new AbortController();
    let cursor = initial;
    async function run() {
      while (!controller.signal.aborted) {
        try {
          const response = await fetch(`/api/widget/events?after=${cursor}`, {
            credentials: "omit",
            headers,
            signal: controller.signal,
          });
          if (response.status === 401 || response.status === 403) {
            invalidate();
            expired();
            return;
          }
          if (!response.ok || !response.body)
            throw new Error("stream_unavailable");
          connection(true);
          update();
          const reader = response.body.getReader(),
            decoder = new TextDecoder();
          let buffer = "";
          try {
            while (!controller.signal.aborted) {
              const { done, value } = await reader.read();
              if (done) break;
              buffer += decoder
                .decode(value, { stream: true })
                .replace(/\r/g, "");
              if (buffer.length > 262144) throw new Error("event_too_large");
              let end: number;
              while ((end = buffer.indexOf("\n\n")) >= 0) {
                const frame = buffer.slice(0, end);
                buffer = buffer.slice(end + 2);
                const id = /^id: (\d+)$/m.exec(frame);
                if (id) cursor = Number(id[1]);
                if (/^event: expired$/m.test(frame)) {
                  invalidate();
                  expired();
                  return;
                }
                if (/^event: update$/m.test(frame)) update();
              }
            }
          } finally {
            await reader.cancel().catch(() => {});
            reader.releaseLock();
          }
        } catch {
          if (controller.signal.aborted) return;
        }
        connection(false);
        await new Promise<void>((resolve) => {
          const finish = () => {
            clearTimeout(id);
            controller.signal.removeEventListener("abort", finish);
            resolve();
          };
          const id = setTimeout(finish, 1200);
          controller.signal.addEventListener("abort", finish, { once: true });
          if (controller.signal.aborted) finish();
        });
      }
    }
    void run();
    return () => {
      controller.abort();
      connection(false);
    };
  };
  let bootstrap: Promise<ClientSession> | null = null;
  return {
    request,
    download: async (path) => {
      if (!path.startsWith("/client/documents/"))
        throw new Error("Недопустимый документ");
      const response = await fetch("/api/widget/" + path.slice(8), {
        credentials: "omit",
        headers,
      });
      if (response.status === 401) invalidate();
      if (!response.ok)
        throw new ApiError(
          response.status,
          "Документ недоступен. Повторите действие.",
        );
      return response.blob();
    },
    subscribe,
    bootstrap: () =>
      bootstrap ??
      (bootstrap = request<ClientSession>("/client/session").finally(() => {
        bootstrap = null;
      })),
  };
}
