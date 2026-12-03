import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, request } from "@/lib/api";

afterEach(() => vi.unstubAllGlobals());
const res = (status: number, body?: unknown, statusText = "") => ({ ok: status < 400, status, statusText, json: async () => { if (body === undefined) throw new Error("no json"); return body; } });

describe("request", () => {
  it("sends JSON, the CSRF header and same-origin credentials", async () => {
    const fetchMock = vi.fn().mockResolvedValue(res(200, { ok: true }));
    vi.stubGlobal("fetch", fetchMock);
    await request("/x", { method: "POST", json: { a: 1 } });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/x");
    expect(init.credentials).toBe("same-origin");
    expect(init.headers["X-Requested-With"]).toBe("devmind");
    expect(init.headers["Content-Type"]).toBe("application/json");
    expect(init.body).toBe('{"a":1}');
  });

  it("maps the backend error envelope to ApiError, including field details", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(res(422, { error: { code: "validation_error", message: "Invalid request", details: { errors: [{ field: "password", message: "too short" }] } } })));
    const err = (await request("/auth/register").catch((e) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 422, code: "validation_error" });
    expect(err.message).toBe("Invalid request: password too short");
  });

  it("falls back to status text for non-JSON error bodies", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(res(502, undefined, "Bad Gateway")));
    await expect(request("/x")).rejects.toMatchObject({ status: 502, code: "http_error", message: "Bad Gateway" });
  });

  it("turns network failures into a readable ApiError with status 0", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(request("/x")).rejects.toMatchObject({ status: 0, code: "network_error" });
  });

  it("returns undefined for 204 responses", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(res(204)));
    await expect(api.repos.remove("abc")).resolves.toBeUndefined();
  });

  it("encodes query parameters", async () => {
    const fetchMock = vi.fn().mockResolvedValue(res(200, {}));
    vi.stubGlobal("fetch", fetchMock);
    await api.repos.file("r1", "src/a b&c.py");
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/repositories/r1/file?path=src%2Fa+b%26c.py");
  });
});
