/* Softline widget v1: public site ID, scoped bearer, no cookies or token URLs. */
(() => {
  "use strict";
  const script = document.currentScript;
  const site = script?.getAttribute("data-site-id");
  if (!script?.src || !site || !/^[a-z0-9][a-z0-9-]{2,63}$/.test(site)) return;
  const backend = new URL(script.src).origin;
  const key = `softline.widget.v1:${backend}:${site}`;
  if (document.querySelector(`softline-support[data-site-id="${site}"]`))
    return;
  const host = document.createElement("softline-support");
  host.setAttribute("data-site-id", site);
  const shadow = host.attachShadow({ mode: "open" });
  const css = document.createElement("link");
  css.rel = "stylesheet";
  css.href = `${backend}/widget-host.css`;
  const launcher = document.createElement("button");
  launcher.className = "launcher";
  launcher.textContent = "Поддержка Softline";
  launcher.setAttribute("aria-expanded", "false");
  launcher.setAttribute("aria-controls", "support-panel");
  const panel = document.createElement("section");
  panel.id = "support-panel";
  panel.hidden = true;
  panel.setAttribute("aria-label", "Поддержка Softline");
  const status = document.createElement("div");
  status.className = "connect-status";
  status.setAttribute("role", "status");
  const retry = document.createElement("button");
  retry.textContent = "Повторить подключение";
  retry.hidden = true;
  const reset = document.createElement("button");
  reset.textContent = "Начать новый чат";
  reset.hidden = true;
  const close = document.createElement("button");
  close.className = "close";
  close.textContent = "Закрыть";
  panel.append(status, retry, reset, close);
  shadow.append(css, launcher, panel);
  document.body.append(host);
  let frame,
    nonce,
    ready = false,
    token = "",
    opening = false,
    established = false,
    requestNumber = 0;
  function readToken() {
    try {
      return localStorage.getItem(key) || "";
    } catch {
      return "";
    }
  }
  function saveToken(value) {
    try {
      localStorage.setItem(key, value);
    } catch {
      /* Memory-only session remains usable. */
    }
  }
  function init() {
    if (ready && token)
      frame.contentWindow.postMessage(
        { type: "support:init", nonce, token, site_id: site },
        backend,
      );
  }
  function hide() {
    panel.hidden = true;
    launcher.setAttribute("aria-expanded", "false");
    launcher.focus();
  }
  function show() {
    panel.hidden = false;
    launcher.setAttribute("aria-expanded", "true");
    if (established) frame.focus();
    else void connect(false);
  }
  async function connect(fresh) {
    if (opening) return;
    opening = true;
    const attempt = ++requestNumber;
    status.textContent = "Подключаем поддержку…";
    status.hidden = false;
    close.hidden = false;
    retry.hidden = reset.hidden = true;
    token = fresh ? "" : token || readToken();
    try {
      const response = await fetch(`${backend}/api/widget/bootstrap`, {
        method: "POST",
        credentials: "omit",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({ site_id: site }),
        signal: AbortSignal.timeout(15000),
      });
      const data = await response.json().catch(() => null);
      if (!response.ok) {
        reset.hidden = response.status !== 401;
        throw new Error(
          data?.detail?.message || "Этот сайт не подключён к чату.",
        );
      }
      if (attempt !== requestNumber) return;
      token = data.token;
      saveToken(token);
      if (frame) frame.remove();
      ready = false;
      nonce = crypto.randomUUID();
      frame = document.createElement("iframe");
      frame.title = "Чат поддержки Softline";
      frame.referrerPolicy = "no-referrer";
      frame.setAttribute(
        "sandbox",
        "allow-scripts allow-same-origin allow-popups allow-popups-to-escape-sandbox allow-downloads allow-forms",
      );
      frame.src = `${backend}/widget?${new URLSearchParams({ site_id: site, parent_origin: location.origin, nonce })}`;
      panel.append(frame);
      status.hidden = true;
      close.hidden = true;
      established = true;
      frame.addEventListener("load", () => {
        if (!panel.hidden) frame.focus();
      });
    } catch (e) {
      status.textContent =
        e.message || "Не удалось подключиться. Проверьте соединение.";
      retry.hidden = false;
    } finally {
      opening = false;
    }
  }
  window.addEventListener("message", (event) => {
    if (
      !frame ||
      event.source !== frame.contentWindow ||
      event.origin !== backend ||
      event.data?.nonce !== nonce
    )
      return;
    if (event.data.type === "support:ready") {
      ready = true;
      init();
    }
    if (event.data.type === "support:close") hide();
    if (event.data.type === "support:expired") {
      frame.remove();
      frame = null;
      ready = established = false;
      status.textContent =
        "Сессия завершилась или доступ к сайту отключён. Можно повторить подключение или начать новый чат.";
      status.hidden = retry.hidden = reset.hidden = false;
      close.hidden = false;
      if (!panel.hidden) reset.focus();
    }
  });
  launcher.addEventListener("click", () => (panel.hidden ? show() : hide()));
  close.addEventListener("click", hide);
  retry.addEventListener("click", () => void connect(false));
  reset.addEventListener("click", () => void connect(true));
  shadow.addEventListener("keydown", (event) => {
    if (event.key === "Escape") hide();
  });
})();
