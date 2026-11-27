import { useEffect, useState } from "react";
import { ClientChat } from "../components/ClientChat";
import type { ClientTransport } from "../api";
import { widgetTransport } from "../widgetTransport";
import { validWidgetOrigin } from "../widgetOrigin";

export function Widget() {
  const [transport, setTransport] = useState<ClientTransport | null>(null);
  const query = new URLSearchParams(location.search),
    site = query.get("site_id"),
    parentOrigin = query.get("parent_origin"),
    nonce = query.get("nonce");
  const valid =
    !!site &&
    !!nonce &&
    /^[a-z0-9][a-z0-9-]{2,63}$/.test(site) &&
    !!parentOrigin &&
    validWidgetOrigin(parentOrigin) &&
    window.parent !== window;
  useEffect(() => {
    if (!valid) return;
    let initialized = false;
    const receive = (event: MessageEvent) => {
      if (
        event.source !== parent ||
        event.origin !== parentOrigin ||
        event.data?.nonce !== nonce ||
        event.data?.type !== "support:init" ||
        initialized
      )
        return;
      if (
        event.data.site_id !== site ||
        typeof event.data.token !== "string" ||
        !/^[-_A-Za-z0-9]{40,128}$/.test(event.data.token)
      )
        return;
      initialized = true;
      setTransport(
        widgetTransport(event.data.token, site!, parentOrigin!, () => {
          parent.postMessage({ type: "support:expired", nonce }, parentOrigin!);
        }),
      );
    };
    window.addEventListener("message", receive);
    parent.postMessage({ type: "support:ready", nonce }, parentOrigin!);
    return () => window.removeEventListener("message", receive);
  }, [valid, site, nonce, parentOrigin]);
  function close() {
    if (valid)
      parent.postMessage({ type: "support:close", nonce }, parentOrigin!);
  }
  return (
    <div className="widget-root">
      {transport ? (
        <ClientChat onClose={close} prefill="" transport={transport} />
      ) : (
        <div className="widget-loading" role="status">
          {valid
            ? "Подключаем поддержку…"
            : "Откройте чат на подключённом сайте."}
        </div>
      )}
    </div>
  );
}
