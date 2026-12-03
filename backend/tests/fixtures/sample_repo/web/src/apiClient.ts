// Frontend HTTP client for talking to the ShopDemo backend.
export interface ApiError {
  status: number;
  message: string;
}

const BASE_URL = "/api";

/** Perform a JSON request, retrying transient network failures and normalising errors. */
export async function request<T>(path: string, init: RequestInit = {}, retries = 2): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    try {
      const res = await fetch(`${BASE_URL}${path}`, {
        ...init,
        headers: { "Content-Type": "application/json", ...(init.headers ?? {}) },
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({ error: res.statusText }));
        throw { status: res.status, message: body.error } as ApiError;
      }
      return (await res.json()) as T;
    } catch (err) {
      if (attempt >= retries || (err as ApiError).status) throw err;
    }
  }
}

export async function login(email: string, password: string): Promise<string> {
  const data = await request<{ token: string }>("/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
  saveToken(data.token);
  return data.token;
}

function saveToken(token: string): void {
  localStorage.setItem("token", token);
}
