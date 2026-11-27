import { useEffect, useRef, useState } from "react";
import type { Subscription } from "../api";

export function useEvents(
  audience: "client" | "staff",
  cursor: number | undefined,
  onUpdate: () => void,
  onExpired: () => void,
  subscribe?: Subscription,
) {
  const update = useRef(onUpdate),
    expired = useRef(onExpired);
  update.current = onUpdate;
  expired.current = onExpired;
  const [connected, setConnected] = useState(false);
  useEffect(() => {
    if (cursor === undefined) return;
    if (subscribe)
      return subscribe(
        cursor,
        () => update.current(),
        () => expired.current(),
        setConnected,
      );
    let events: EventSource | undefined;
    let lastSeen = cursor;
    let ended = false;
    function connect() {
      if (ended) return;
      events?.close();
      events = new EventSource(`/api/${audience}/events?after=${lastSeen}`);
      events.onopen = () => {
        setConnected(true);
        update.current();
      };
      events.onerror = () => setConnected(false);
      events.addEventListener("update", (event) => {
        const id = Number(event.lastEventId);
        if (Number.isSafeInteger(id)) lastSeen = Math.max(lastSeen, id);
        update.current();
      });
      events.addEventListener("expired", () => {
        ended = true;
        events?.close();
        setConnected(false);
        expired.current();
      });
    }
    function disconnect() {
      events?.close();
      setConnected(false);
    }
    window.addEventListener("online", connect);
    window.addEventListener("offline", disconnect);
    connect();
    return () => {
      ended = true;
      window.removeEventListener("online", connect);
      window.removeEventListener("offline", disconnect);
      disconnect();
    };
  }, [audience, cursor, subscribe]);
  return connected;
}
