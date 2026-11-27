import { useEffect, useState } from "react";
import { api, ApiError } from "../api";
import type { StaffSession } from "../api";
import { ErrorNote, Logo } from "../components/ui";
import { Login } from "./Login";
import { Workspace } from "./Workspace";

export function Admin() {
  const [session, setSession] = useState<StaffSession | null>(null),
    [loading, setLoading] = useState(true),
    [error, setError] = useState("");
  useEffect(() => {
    api<StaffSession>("/staff/session")
      .then(setSession)
      .catch((e) => {
        if (!(e instanceof ApiError && e.status === 401)) setError(e.message);
      })
      .finally(() => setLoading(false));
  }, []);
  if (loading)
    return (
      <div className="loading-screen">
        <Logo />
        <p>Открываем рабочее пространство…</p>
      </div>
    );
  if (!session)
    return (
      <>
        <ErrorNote message={error} />
        <Login
          onLogin={(s) => {
            setError("");
            setSession(s);
          }}
        />
      </>
    );
  return <Workspace session={session} onLogout={() => setSession(null)} />;
}
