import { describe, expect, it, vi, afterEach } from "vitest";
import { ApiError } from "@/lib/api";
import { parseSSE, streamChat } from "@/lib/sse";

function streamOf(chunks: string[]): ReadableStream<Uint8Array> {
  const enc = new TextEncoder();
  return new ReadableStream({ start(c) { chunks.forEach((x) => c.enqueue(enc.encode(x))); c.close(); } });
}
async function collect(s: ReadableStream<Uint8Array>) {
  const out = [];
  for await (const e of parseSSE(s)) out.push(e);
  return out;
}

afterEach(() => vi.unstubAllGlobals());

describe("parseSSE", () => {
  it("parses events split across arbitrary chunk boundaries", async () => {
    const raw = 'event: token\ndata: {"text":"hel"}\n\nevent: token\ndata: {"text":"lo"}\n\n';
    const parts = [raw.slice(0, 7), raw.slice(7, 30), raw.slice(30, 55), raw.slice(55)];
    const events = await collect(streamOf(parts));
    expect(events.map((e) => e.data.text)).toEqual(["hel", "lo"]);
  });

  it("handles multi-byte characters split across chunks", async () => {
    const bytes = new TextEncoder().encode('event: token\ndata: {"text":"héllo ✓"}\n\n');
    const s = new ReadableStream<Uint8Array>({ start(c) { c.enqueue(bytes.slice(0, 22)); c.enqueue(bytes.slice(22)); c.close(); } });
    expect((await collect(s))[0].data.text).toBe("héllo ✓");
  });

  it("ignores malformed JSON and empty blocks instead of throwing", async () => {
    const events = await collect(streamOf(["event: token\ndata: {not json}\n\n\n\n", 'event: final\ndata: {"answer":"x"}\n\n']));
    expect(events).toEqual([{ event: "final", data: { answer: "x" } }]);
  });

  it("parses a trailing event without the final blank line", async () => {
    const events = await collect(streamOf(['event: final\ndata: {"a":1}']));
    expect(events).toHaveLength(1);
  });
});

describe("streamChat", () => {
  const handlers = () => ({ onStatus: vi.fn(), onSources: vi.fn(), onToken: vi.fn(), onFinal: vi.fn() });

  it("dispatches status, sources, token and final events", async () => {
    const body = [
      'event: status\ndata: {"stage":"retrieving"}\n\n',
      'event: sources\ndata: {"sources":[{"ref":"S1"}]}\n\n',
      'event: token\ndata: {"text":"Hi"}\n\n',
      'event: final\ndata: {"answer":"Hi [S1]","citations":[]}\n\n',
      "event: done\ndata: {}\n\n",
    ];
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, body: streamOf(body) }));
    const h = handlers();
    await streamChat("r1", { content: "q" }, h);
    expect(h.onStatus).toHaveBeenCalledWith("retrieving");
    expect(h.onSources).toHaveBeenCalledWith([{ ref: "S1" }]);
    expect(h.onToken).toHaveBeenCalledWith("Hi");
    expect(h.onFinal).toHaveBeenCalledWith(expect.objectContaining({ answer: "Hi [S1]" }));
  });

  it("throws ApiError carrying the server message for HTTP errors", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 409, statusText: "Conflict", json: async () => ({ error: { code: "conflict", message: "Repository is indexing." } }) }));
    await expect(streamChat("r1", { content: "q" }, handlers())).rejects.toMatchObject({ status: 409, code: "conflict", message: "Repository is indexing." });
  });

  it("surfaces in-stream error events", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, body: streamOf(['event: error\ndata: {"code":"llm_error","message":"Provider unavailable"}\n\n']) }));
    await expect(streamChat("r1", { content: "q" }, handlers())).rejects.toMatchObject({ code: "llm_error", message: "Provider unavailable" });
  });

  it("reports network failures as ApiError and passes AbortError through", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("fetch failed")));
    await expect(streamChat("r1", { content: "q" }, handlers())).rejects.toBeInstanceOf(ApiError);
    const abort = Object.assign(new Error("aborted"), { name: "AbortError" });
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(abort));
    await expect(streamChat("r1", { content: "q" }, handlers())).rejects.toMatchObject({ name: "AbortError" });
  });
});
