import { ApiError } from "./api";
import type { Citation } from "./types";

export interface SSEEvent { event: string; data: Record<string, unknown> }

/** Incremental Server-Sent-Events parser; tolerant to chunk boundaries anywhere in the stream. */
export async function* parseSSE(stream: ReadableStream<Uint8Array>): AsyncGenerator<SSEEvent> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let idx: number;
      while ((idx = buffer.indexOf("\n\n")) !== -1) {
        const block = buffer.slice(0, idx);
        buffer = buffer.slice(idx + 2);
        const ev = parseBlock(block);
        if (ev) yield ev;
      }
    }
    buffer += decoder.decode();
    const tail = parseBlock(buffer.trim());
    if (tail) yield tail;
  } finally {
    reader.releaseLock();
  }
}

function parseBlock(block: string): SSEEvent | null {
  if (!block.trim()) return null;
  let event = "message";
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
  }
  if (!data.length) return null;
  try {
    return { event, data: JSON.parse(data.join("\n")) };
  } catch {
    return null;
  }
}

export interface ChatFinal {
  answer: string; citations: Citation[]; retrieved_sources: Citation[]; warnings: string[]; confidence: "high" | "medium" | "low"; evidence: string;
  insufficient_evidence: boolean; conversation_id: string; message_id: string; meta: { llm?: { provider: string; model: string | null; configured: boolean }; mode?: string; timings_ms?: Record<string, number> };
}

export interface ChatHandlers {
  onStatus?: (stage: string) => void;
  onSources?: (sources: Citation[]) => void;
  onToken?: (text: string) => void;
  onFinal?: (final: ChatFinal) => void;
}

export async function streamChat(repoId: string, body: { content: string; conversation_id?: string }, handlers: ChatHandlers, signal?: AbortSignal): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`/api/v1/repositories/${repoId}/chat`, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-Requested-With": "devmind", Accept: "text/event-stream" },
      body: JSON.stringify({ ...body, stream: true }),
      signal,
    });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(0, "network_error", "Cannot reach the DevMind API.");
  }
  if (!res.ok || !res.body) {
    let msg = res.statusText;
    let code = "http_error";
    try {
      const j = await res.json();
      msg = j.error?.message ?? msg;
      code = j.error?.code ?? code;
    } catch { /* ignore */ }
    throw new ApiError(res.status, code, msg);
  }
  for await (const { event, data } of parseSSE(res.body)) {
    if (event === "status") handlers.onStatus?.(String(data.stage ?? ""));
    else if (event === "sources") handlers.onSources?.(data.sources as Citation[]);
    else if (event === "token") handlers.onToken?.(String(data.text ?? ""));
    else if (event === "final") handlers.onFinal?.(data as unknown as ChatFinal);
    else if (event === "error") throw new ApiError(502, String(data.code ?? "error"), String(data.message ?? "The request failed"));
  }
}
