"use client";

import { useState } from "react";
import { AlertTriangle, Check, Copy, Info } from "lucide-react";
import type { Citation, MessageMeta } from "@/lib/types";
import { Badge } from "@/components/ui/badge";
import { Markdown } from "@/components/markdown";

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources: Citation[];          // validated citations
  retrieved: Citation[];        // everything retrieved for this answer (superset)
  meta: MessageMeta;
  streaming?: boolean;
  status?: string;
  error?: string;
}

const CONF: Record<string, { variant: "success" | "warning" | "destructive"; label: string }> = {
  high: { variant: "success", label: "High confidence" },
  medium: { variant: "warning", label: "Medium confidence" },
  low: { variant: "destructive", label: "Low confidence" },
};

export function MessageView({ m, activeRef, onCitation }: { m: ChatMessage; activeRef: string | null; onCitation: (c: Citation) => void }) {
  const [copied, setCopied] = useState(false);
  if (m.role === "user")
    return (
      <div className="flex justify-end"><div className="max-w-[85%] whitespace-pre-wrap break-words rounded-lg bg-primary/15 px-3.5 py-2 text-[13.5px]">{m.content}</div></div>
    );

  const conf = m.meta.confidence ? CONF[m.meta.confidence] : null;
  const mode = m.meta.meta?.mode;
  const known = m.retrieved.length ? m.retrieved : m.sources;

  return (
    <div className="space-y-2" data-testid="assistant-message">
      {m.error ? (
        <div role="alert" className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-[13px] text-destructive">{m.error}</div>
      ) : (
        <>
          {m.streaming && !m.content && <p className="text-[13px] text-muted-foreground" role="status">{m.status ?? "Working…"}<span className="ml-1 animate-pulse">●</span></p>}
          {m.content && <Markdown content={m.content} citations={known} activeRef={activeRef} onCitationClick={onCitation} />}
          {m.streaming && m.content && <span className="inline-block h-3 w-1.5 animate-pulse bg-primary align-middle" aria-hidden />}
        </>
      )}

      {!m.streaming && !m.error && (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-1.5">
            {conf && <Badge variant={conf.variant}>{conf.label}</Badge>}
            {m.meta.evidence && <Badge>Evidence: {m.meta.evidence}</Badge>}
            {mode === "extractive" && <Badge variant="warning" title="No LLM is configured, so this answer is assembled from retrieved code only.">Extractive mode</Badge>}
            {m.meta.meta?.llm?.model && <Badge>{m.meta.meta.llm.model}</Badge>}
            <button type="button" onClick={() => { void navigator.clipboard?.writeText(m.content); setCopied(true); setTimeout(() => setCopied(false), 1500); }}
              className="ml-auto inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11.5px] text-muted-foreground hover:bg-surface-2 hover:text-foreground" aria-label="Copy answer">
              {copied ? <Check className="size-3" /> : <Copy className="size-3" />}{copied ? "Copied" : "Copy"}
            </button>
          </div>
          {m.meta.insufficient_evidence && <p className="flex gap-1.5 text-[12.5px] text-warning"><Info className="mt-0.5 size-3.5 shrink-0" aria-hidden />The retrieved code did not contain enough evidence to answer confidently.</p>}
          {m.meta.warnings?.map((w) => <p key={w} className="flex gap-1.5 text-[12.5px] text-warning"><AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden />{w}</p>)}
          {m.sources.length > 0 && (
            <div className="flex flex-wrap gap-1.5" aria-label="Cited sources">
              {m.sources.map((c) => (
                <button key={c.ref + c.chunk_id} type="button" onClick={() => onCitation(c)}
                  className={`inline-flex max-w-full items-center gap-1.5 rounded-md border px-2 py-1 text-left font-mono text-[11.5px] hover:border-input ${activeRef === c.ref ? "border-primary bg-primary/10" : "bg-surface-2/50"}`}>
                  <span className="font-semibold text-primary">{c.ref}</span>
                  <span className="truncate">{c.file_path}:{c.start_line}-{c.end_line}</span>
                </button>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
