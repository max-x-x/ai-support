import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Conversation } from "../api";

type Page = { items: Conversation[]; next_cursor: string | null };

export function useConversationQueue(
  filter: string,
  search: string,
  onError: (e: unknown) => void,
) {
  const key = JSON.stringify([filter, search]);
  const [navigation, setNavigation] = useState<{
    key: string;
    cursors: (string | null)[];
  }>({ key, cursors: [null] });
  const cursors = navigation.key === key ? navigation.cursors : [null];
  const cursor = cursors[cursors.length - 1];
  useEffect(() => {
    setNavigation((old) => (old.key === key ? old : { key, cursors: [null] }));
  }, [key]);
  const params = new URLSearchParams({ filter, q: search });
  if (cursor) params.set("cursor", cursor);
  const path = "/staff/conversations?" + params.toString();
  const [page, setPage] = useState<Page & { path: string }>({
    items: [],
    next_cursor: null,
    path: "",
  });
  const [loading, setLoading] = useState(false);
  const sequence = useRef(0),
    currentPath = useRef(path),
    error = useRef(onError);
  currentPath.current = path;
  error.current = onError;
  const reload = useCallback(async () => {
    const request = ++sequence.current;
    setLoading(true);
    try {
      const result = await api<Page>(path);
      if (sequence.current === request && currentPath.current === path)
        setPage({ ...result, path });
    } catch (e) {
      if (sequence.current === request && currentPath.current === path)
        error.current(e);
    } finally {
      if (sequence.current === request) setLoading(false);
    }
  }, [path]);
  useEffect(() => {
    // Coalesce typing; stale responses cannot replace a different filter/page.
    const timer = setTimeout(() => void reload(), 180);
    return () => {
      clearTimeout(timer);
      sequence.current++;
    };
  }, [reload]);
  const visible = page.path === path;
  return {
    items: visible ? page.items : [],
    loading,
    reload,
    pageNumber: cursors.length,
    hasPrevious: cursors.length > 1,
    hasNext: visible && !!page.next_cursor,
    next: () => {
      if (visible && page.next_cursor)
        setNavigation({ key, cursors: [...cursors, page.next_cursor] });
    },
    previous: () => setNavigation({ key, cursors: cursors.slice(0, -1) }),
    first: () => setNavigation({ key, cursors: [null] }),
  };
}
