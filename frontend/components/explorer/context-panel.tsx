"use client";

import Link from "next/link";
import { AlertTriangle, FileCode2, MessageSquare, ShieldAlert } from "lucide-react";
import { formatBytes } from "@/lib/utils";
import type { FileDetail } from "@/lib/types";
import { Badge } from "@/components/ui/badge";

export function ContextPanel({ repoId, file, activeLine, onJump }: { repoId: string; file: FileDetail | undefined; activeLine: number | null; onJump: (line: number, end: number) => void }) {
  if (!file) return <p className="p-4 text-[13px] text-muted-foreground">Select a file to see its symbols and metadata.</p>;
  const ask = `/repositories/${repoId}/chat?q=${encodeURIComponent(`Explain what ${file.path} does and how it is used.`)}`;
  return (
    <div className="flex h-full flex-col overflow-y-auto text-[12.5px]">
      <section className="space-y-2 border-b p-3">
        <div className="flex items-center gap-1.5 font-medium"><FileCode2 className="size-3.5 text-primary" aria-hidden /><span className="truncate font-mono" title={file.path}>{file.path.split("/").pop()}</span></div>
        <dl className="grid grid-cols-2 gap-x-2 gap-y-1 text-muted-foreground">
          <dt>Language</dt><dd className="text-right text-foreground">{file.language ?? "unknown"}</dd>
          <dt>Lines</dt><dd className="text-right tabular-nums text-foreground">{file.line_count}</dd>
          <dt>Size</dt><dd className="text-right tabular-nums text-foreground">{formatBytes(file.size_bytes)}</dd>
          <dt>Chunks</dt><dd className="text-right tabular-nums text-foreground">{file.chunk_count}</dd>
          <dt>Parser</dt><dd className="text-right text-foreground">{file.parse_method ?? "—"}</dd>
        </dl>
        {file.parse_error && <p className="flex gap-1.5 text-warning"><AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden />Parse issue: {file.parse_error}. Fallback chunking was used.</p>}
        {file.has_redactions && <p className="flex gap-1.5 text-warning"><ShieldAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />Secret-like values were redacted before indexing (line numbers preserved).</p>}
        <Link href={ask} className="inline-flex items-center gap-1.5 text-primary hover:underline"><MessageSquare className="size-3.5" aria-hidden />Ask about this file</Link>
      </section>

      <section className="border-b p-3">
        <h3 className="mb-1.5 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Symbols ({file.symbols.length})</h3>
        {file.symbols.length === 0 ? <p className="text-muted-foreground">No symbols extracted.</p> : (
          <ul className="space-y-0.5">
            {file.symbols.map((s) => (
              <li key={s.id}>
                <button type="button" onClick={() => onJump(s.start_line, s.end_line)} className={`flex w-full items-center gap-2 rounded px-1.5 py-1 text-left hover:bg-surface-2 ${activeLine !== null && activeLine >= s.start_line && activeLine <= s.end_line ? "bg-primary/10" : ""}`}>
                  <Badge className="shrink-0">{s.kind}</Badge>
                  <span className="min-w-0 flex-1 truncate font-mono">{s.parent_name ? `${s.parent_name}.` : ""}{s.name}</span>
                  <span className="shrink-0 tabular-nums text-muted-foreground">{s.start_line}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      {file.imports.length > 0 && (
        <section className="p-3">
          <h3 className="mb-1.5 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Imports ({file.imports.length})</h3>
          <ul className="space-y-0.5 font-mono text-muted-foreground">{file.imports.slice(0, 30).map((i) => <li key={i} className="truncate" title={i}>{i}</li>)}</ul>
        </section>
      )}
    </div>
  );
}
