import type {
  ConnectResponse, Conversation, ConversationDetail, Dashboard, FileDetail, FileEntry, IndexingJob, Investigation, IssueSummary, LLMSettings,
  Repository, SearchResponse, Symbol as CodeSymbol, User,
} from "./types";

const BASE = "/api/v1";

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public details: Record<string, unknown> = {}) {
    super(message);
    this.name = "ApiError";
  }
}

async function toApiError(res: Response): Promise<ApiError> {
  try {
    const body = await res.json();
    const e = body?.error;
    if (e) {
      const fieldMsg = Array.isArray(e.details?.errors) && e.details.errors.length ? `: ${e.details.errors.map((x: { field: string; message: string }) => `${x.field} ${x.message}`).join("; ")}` : "";
      return new ApiError(res.status, e.code ?? "error", `${e.message}${fieldMsg}`, e.details ?? {});
    }
  } catch {
    /* non-JSON error body */
  }
  return new ApiError(res.status, "http_error", res.statusText || `Request failed (${res.status})`);
}

export async function request<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, headers, ...rest } = init;
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      credentials: "same-origin",
      ...rest,
      headers: { "X-Requested-With": "devmind", ...(json !== undefined ? { "Content-Type": "application/json" } : {}), ...headers },
      body: json !== undefined ? JSON.stringify(json) : rest.body,
    });
  } catch {
    throw new ApiError(0, "network_error", "Cannot reach the DevMind API. Check your connection and that the backend is running.");
  }
  if (!res.ok) throw await toApiError(res);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const fetcher = <T,>(path: string) => request<T>(path);

const q = (params: Record<string, string | number | undefined | null>) => {
  const s = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => v !== undefined && v !== null && s.set(k, String(v)));
  const str = s.toString();
  return str ? `?${str}` : "";
};

export const api = {
  auth: {
    register: (b: { email: string; password: string; display_name: string }) => request<{ user: User }>("/auth/register", { method: "POST", json: b }),
    login: (b: { email: string; password: string }) => request<{ user: User }>("/auth/login", { method: "POST", json: b }),
    logout: () => request<void>("/auth/logout", { method: "POST" }),
    me: () => request<User>("/auth/me"),
    updateProfile: (display_name: string) => request<User>("/auth/me", { method: "PATCH", json: { display_name } }),
    changePassword: (b: { current_password: string; new_password: string }) => request<void>("/auth/change-password", { method: "POST", json: b }),
  },
  repos: {
    list: () => request<Repository[]>("/repositories"),
    get: (id: string) => request<Repository>(`/repositories/${id}`),
    connect: (url: string) => request<ConnectResponse>("/repositories", { method: "POST", json: { url } }),
    remove: (id: string) => request<void>(`/repositories/${id}`, { method: "DELETE" }),
    cancel: (id: string) => request<IndexingJob>(`/repositories/${id}/cancel`, { method: "POST" }),
    reindex: (id: string) => request<IndexingJob>(`/repositories/${id}/reindex`, { method: "POST" }),
    latestJob: (id: string) => request<IndexingJob>(`/repositories/${id}/jobs/latest`),
    tree: (id: string) => request<FileEntry[]>(`/repositories/${id}/tree`),
    file: (id: string, path: string) => request<FileDetail>(`/repositories/${id}/file${q({ path })}`),
    symbols: (id: string, query?: string) => request<CodeSymbol[]>(`/repositories/${id}/symbols${q({ q: query, limit: 50 })}`),
    search: (id: string, body: { query: string; top_k?: number; mode?: string; language?: string }) => request<SearchResponse>(`/repositories/${id}/search`, { method: "POST", json: body }),
    issues: (id: string) => request<IssueSummary[]>(`/repositories/${id}/issues`),
  },
  chat: {
    conversations: (repoId: string) => request<Conversation[]>(`/repositories/${repoId}/conversations`),
    get: (id: string) => request<ConversationDetail>(`/conversations/${id}`),
    remove: (id: string) => request<void>(`/conversations/${id}`, { method: "DELETE" }),
  },
  investigations: {
    list: (repoId: string) => request<Investigation[]>(`/repositories/${repoId}/investigations`),
    get: (id: string) => request<Investigation>(`/investigations/${id}`),
    start: (repoId: string, body: { issue_url?: string; issue_number?: number }) => request<Investigation>(`/repositories/${repoId}/investigations`, { method: "POST", json: body }),
    remove: (id: string) => request<void>(`/investigations/${id}`, { method: "DELETE" }),
  },
  account: {
    dashboard: () => request<Dashboard>("/dashboard"),
    llm: () => request<LLMSettings>("/settings/llm"),
    updateLlm: (b: { provider: string | null; model?: string | null; api_key?: string | null }) => request<LLMSettings>("/settings/llm", { method: "PUT", json: b }),
    deleteKey: (provider: string) => request<void>(`/settings/llm/keys/${provider}`, { method: "DELETE" }),
  },
};
