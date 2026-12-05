export type Role = "agent" | "supervisor";

export interface Session {
  token: string;
  role: Role;
  email: string;
}

export interface Source {
  n: number;
  chunk_id: number;
  document_id: number;
  title: string;
  heading: string;
  content: string;
  cited: boolean;
}

export interface AskResponse {
  answer: string;
  answerable: boolean;
  sources: Source[];
  timings_ms: { retrieval: number; generation: number; total: number };
}

export interface DocumentInfo {
  id: number;
  slug: string;
  title: string;
  filename: string;
  n_chunks: number;
  created_at: string;
}

export interface Stats {
  questions: number;
  unanswered: number;
  median_latency_ms: number;
  unanswered_questions: { question: string; created_at: string }[];
  top_documents: { title: string; citations: number }[];
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

const SESSION_KEY = "rag-session";

export function loadSession(): Session | null {
  const raw = localStorage.getItem(SESSION_KEY);
  return raw ? (JSON.parse(raw) as Session) : null;
}

export function saveSession(session: Session | null): void {
  if (session) localStorage.setItem(SESSION_KEY, JSON.stringify(session));
  else localStorage.removeItem(SESSION_KEY);
}

async function request<T>(path: string, init: RequestInit = {}, token?: string): Promise<T> {
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const resp = await fetch(path, { ...init, headers });
  if (!resp.ok) {
    let detail = resp.statusText;
    try {
      const body = await resp.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* not JSON */
    }
    throw new ApiError(resp.status, detail);
  }
  return resp.status === 204 ? (undefined as T) : ((await resp.json()) as T);
}

export const api = {
  login: (email: string, password: string) =>
    request<Session>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  ask: (token: string, question: string) =>
    request<AskResponse>("/api/ask", { method: "POST", body: JSON.stringify({ question }) }, token),
  documents: (token: string) => request<DocumentInfo[]>("/api/documents", {}, token),
  upload: (token: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<{ title: string; n_chunks: number; status: string }>(
      "/api/documents",
      { method: "POST", body: form },
      token,
    );
  },
  deleteDocument: (token: string, id: number) =>
    request<void>(`/api/documents/${id}`, { method: "DELETE" }, token),
  stats: (token: string) => request<Stats>("/api/stats", {}, token),
  createUser: (token: string, email: string, password: string, role: Role) =>
    request<{ email: string }>(
      "/api/auth/users",
      { method: "POST", body: JSON.stringify({ email, password, role }) },
      token,
    ),
};
