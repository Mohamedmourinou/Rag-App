import { useCallback, useEffect, useState } from "react";
import { api, type DocumentInfo } from "../api";

export default function Documents({ token, onError }: { token: string; onError: (e: unknown) => string }) {
  const [docs, setDocs] = useState<DocumentInfo[]>([]);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(async () => {
    try {
      setDocs(await api.documents(token));
    } catch (err) {
      setMessage(onError(err));
    }
  }, [token, onError]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const upload = async (files: FileList | null) => {
    if (!files?.length) return;
    setBusy(true);
    setMessage(null);
    const done: string[] = [];
    try {
      for (const file of Array.from(files)) {
        const r = await api.upload(token, file);
        const status = { created: "ajouté", updated: "mis à jour", unchanged: "inchangé" }[r.status];
        done.push(`${r.title} : ${status} (${r.n_chunks} extraits)`);
      }
      setMessage(done.join(" · "));
    } catch (err) {
      setMessage(onError(err));
    } finally {
      setBusy(false);
      void refresh();
    }
  };

  const remove = async (doc: DocumentInfo) => {
    if (!confirm(`Supprimer « ${doc.title} » de la base de connaissances ?`)) return;
    try {
      await api.deleteDocument(token, doc.id);
      void refresh();
    } catch (err) {
      setMessage(onError(err));
    }
  };

  return (
    <div className="panel">
      <div className="panel-head">
        <div>
          <h2>Base de connaissances</h2>
          <p className="muted">
            {docs.length} documents · {docs.reduce((n, d) => n + d.n_chunks, 0)} extraits indexés. Un
            document renvoyé avec le même nom remplace l'ancienne version.
          </p>
        </div>
        <label className={`primary upload ${busy ? "disabled" : ""}`}>
          {busy ? "Indexation…" : "Ajouter des documents"}
          <input
            type="file"
            accept=".md,.txt,.pdf"
            multiple
            hidden
            disabled={busy}
            onChange={(e) => void upload(e.target.files)}
          />
        </label>
      </div>
      {message && <p className="notice">{message}</p>}
      <table>
        <thead>
          <tr>
            <th>Titre</th>
            <th>Fichier</th>
            <th>Extraits</th>
            <th>Mis à jour</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {docs.map((d) => (
            <tr key={d.id}>
              <td>{d.title}</td>
              <td className="muted">{d.filename}</td>
              <td>{d.n_chunks}</td>
              <td className="muted">{new Date(d.created_at).toLocaleDateString("fr-FR")}</td>
              <td>
                <button className="link danger" onClick={() => void remove(d)}>
                  Supprimer
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
