import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, type Role, type Stats } from "../api";

export default function Supervision({ token, onError }: { token: string; onError: (e: unknown) => string }) {
  const [stats, setStats] = useState<Stats | null>(null);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<Role>("agent");
  const [message, setMessage] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setStats(await api.stats(token));
    } catch (err) {
      setMessage(onError(err));
    }
  }, [token, onError]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const createUser = async (e: FormEvent) => {
    e.preventDefault();
    try {
      const user = await api.createUser(token, email, password, role);
      setMessage(`Compte créé : ${user.email}`);
      setEmail("");
      setPassword("");
    } catch (err) {
      setMessage(onError(err));
    }
  };

  const rate = stats && stats.questions ? Math.round((100 * stats.unanswered) / stats.questions) : 0;

  return (
    <div className="panel">
      <div className="panel-head">
        <h2>Supervision · 7 derniers jours</h2>
        <button onClick={() => void refresh()}>Actualiser</button>
      </div>
      {stats && (
        <div className="tiles">
          <div className="tile">
            <span>{stats.questions}</span>questions posées
          </div>
          <div className="tile">
            <span>{rate} %</span>sans réponse dans la base
          </div>
          <div className="tile">
            <span>{(stats.median_latency_ms / 1000).toFixed(1)} s</span>temps de réponse médian
          </div>
        </div>
      )}
      <div className="columns">
        <section>
          <h3>Questions sans réponse</h3>
          <p className="muted">Ce qui manque à la base de connaissances : sujets à documenter en priorité.</p>
          <ul className="list">
            {stats?.unanswered_questions.map((q, i) => (
              <li key={i}>
                {q.question}
                <small className="muted"> · {new Date(q.created_at).toLocaleString("fr-FR")}</small>
              </li>
            ))}
            {stats && stats.unanswered_questions.length === 0 && <li className="muted">Aucune.</li>}
          </ul>
        </section>
        <section>
          <h3>Documents les plus cités</h3>
          <ul className="list">
            {stats?.top_documents.map((d) => (
              <li key={d.title}>
                {d.title} <small className="muted">· {d.citations} citations</small>
              </li>
            ))}
          </ul>
          <h3>Créer un compte</h3>
          <form onSubmit={createUser} className="inline-form">
            <input type="email" placeholder="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
            <input
              type="password"
              placeholder="mot de passe (8 caractères min.)"
              minLength={8}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
            <select value={role} onChange={(e) => setRole(e.target.value as Role)}>
              <option value="agent">Conseiller</option>
              <option value="supervisor">Superviseur</option>
            </select>
            <button className="primary">Créer</button>
          </form>
        </section>
      </div>
      {message && <p className="notice">{message}</p>}
    </div>
  );
}
