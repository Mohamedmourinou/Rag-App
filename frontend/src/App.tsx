import { useCallback, useState } from "react";
import { ApiError, loadSession, saveSession, type Session } from "./api";
import Assistant from "./pages/Assistant";
import Documents from "./pages/Documents";
import Login from "./pages/Login";
import Supervision from "./pages/Supervision";

type Page = "assistant" | "documents" | "supervision";

export default function App() {
  const [session, setSession] = useState<Session | null>(loadSession);
  const [page, setPage] = useState<Page>("assistant");

  const login = (s: Session) => {
    saveSession(s);
    setSession(s);
  };
  const logout = useCallback(() => {
    saveSession(null);
    setSession(null);
    setPage("assistant");
  }, []);
  // Any 401 (expired 8-hour token) sends the user back to the login page.
  const onError = useCallback(
    (err: unknown): string => {
      if (err instanceof ApiError && err.status === 401) logout();
      return err instanceof Error ? err.message : "Erreur inattendue";
    },
    [logout],
  );

  if (!session) return <Login onLogin={login} />;

  const supervisor = session.role === "supervisor";
  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="logo">L</span>
          <div>
            <strong>Assistant conseillers</strong>
            <small>Lumio Télécom · base de connaissances</small>
          </div>
        </div>
        <nav>
          <button className={page === "assistant" ? "active" : ""} onClick={() => setPage("assistant")}>
            Assistant
          </button>
          {supervisor && (
            <>
              <button className={page === "documents" ? "active" : ""} onClick={() => setPage("documents")}>
                Documents
              </button>
              <button
                className={page === "supervision" ? "active" : ""}
                onClick={() => setPage("supervision")}
              >
                Supervision
              </button>
            </>
          )}
        </nav>
        <div className="user">
          <span>
            {session.email} · {supervisor ? "superviseur" : "conseiller"}
          </span>
          <button className="link" onClick={logout}>
            Déconnexion
          </button>
        </div>
      </header>
      <main>
        {page === "assistant" && <Assistant token={session.token} onError={onError} />}
        {page === "documents" && supervisor && <Documents token={session.token} onError={onError} />}
        {page === "supervision" && supervisor && <Supervision token={session.token} onError={onError} />}
      </main>
    </div>
  );
}
