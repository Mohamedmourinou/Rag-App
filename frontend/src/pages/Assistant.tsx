import { Fragment, useState, type FormEvent, type ReactNode } from "react";
import { api, type AskResponse } from "../api";

const EXAMPLES = [
  "Le client a plus internet depuis ce matin, je commence par quoi ?",
  "Délai pour un technicien sur une ligne fibre ?",
  "Il part vivre au Canada, il paie des frais de résiliation ?",
  "Prélèvement rejeté pour 90 €, quelles options pour le client ?",
];

interface Turn {
  question: string;
  response?: AskResponse;
  error?: string;
}

/** Turns "… 48 heures [1]." into text with clickable citation chips. */
function withCitations(text: string, onCite: (n: number) => void): ReactNode[] {
  return text.split(/(\[\d+(?:\s*[,;]\s*\d+)*\])/g).map((part, i) => {
    const match = part.match(/^\[(.+)\]$/);
    if (!match) return <Fragment key={i}>{part}</Fragment>;
    return (
      <Fragment key={i}>
        {match[1].split(/\s*[,;]\s*/).map((n) => (
          <button key={n} className="cite" onClick={() => onCite(Number(n))} title={`Voir la source ${n}`}>
            {n}
          </button>
        ))}
      </Fragment>
    );
  });
}

export default function Assistant({ token, onError }: { token: string; onError: (e: unknown) => string }) {
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const [focused, setFocused] = useState<number | null>(null);

  const current = turns[turns.length - 1]?.response;

  const ask = async (text: string) => {
    const q = text.trim();
    if (q.length < 3 || busy) return;
    setBusy(true);
    setQuestion("");
    setFocused(null);
    setTurns((t) => [...t, { question: q }]);
    try {
      const response = await api.ask(token, q);
      setTurns((t) => [...t.slice(0, -1), { question: q, response }]);
    } catch (err) {
      setTurns((t) => [...t.slice(0, -1), { question: q, error: onError(err) }]);
    } finally {
      setBusy(false);
    }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void ask(question);
  };

  return (
    <div className="assistant">
      <section className="conversation">
        {turns.length === 0 && (
          <div className="empty">
            <h2>Posez la question du client</h2>
            <p className="muted">
              Les réponses viennent uniquement de la base de connaissances, avec leurs sources. Si
              l'information n'y est pas, l'assistant le dit au lieu d'inventer.
            </p>
            <div className="examples">
              {EXAMPLES.map((ex) => (
                <button key={ex} onClick={() => void ask(ex)}>
                  {ex}
                </button>
              ))}
            </div>
          </div>
        )}
        {turns.map((turn, i) => (
          <div key={i} className="turn">
            <p className="question">{turn.question}</p>
            {!turn.response && !turn.error && <p className="answer pending">Recherche dans la base…</p>}
            {turn.error && <p className="answer error">{turn.error}</p>}
            {turn.response && (
              <div className={`answer ${turn.response.answerable ? "" : "escalate"}`}>
                {!turn.response.answerable && <strong className="badge">Escalade conseillée</strong>}
                <div className="text">
                  {withCitations(turn.response.answer, (n) => {
                    if (i === turns.length - 1) setFocused(n);
                  })}
                </div>
                <small className="muted">
                  {turn.response.sources.filter((s) => s.cited).length} source(s) citée(s) ·{" "}
                  {(turn.response.timings_ms.total / 1000).toFixed(1)} s
                </small>
              </div>
            )}
          </div>
        ))}
        <form onSubmit={submit} className="composer">
          <input
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ex. : délai de portabilité du numéro ?"
            disabled={busy}
            autoFocus
          />
          <button className="primary" disabled={busy || question.trim().length < 3}>
            Demander
          </button>
        </form>
      </section>

      <aside className="sources">
        <h3>Sources</h3>
        {!current && <p className="muted">Les extraits utilisés pour la réponse s'afficheront ici.</p>}
        {current && current.sources.length === 0 && (
          <p className="muted">Aucun extrait pertinent dans la base de connaissances.</p>
        )}
        {current?.sources.map((s) => (
          <article
            key={s.chunk_id}
            className={`source ${s.cited ? "cited" : ""} ${focused === s.n ? "focused" : ""}`}
            onClick={() => setFocused(s.n)}
          >
            <header>
              <span className="num">{s.n}</span>
              <div>
                <strong>{s.title}</strong>
                {s.heading && <small>{s.heading}</small>}
              </div>
              {!s.cited && <small className="muted">non citée</small>}
            </header>
            <p>{s.content}</p>
          </article>
        ))}
      </aside>
    </div>
  );
}
