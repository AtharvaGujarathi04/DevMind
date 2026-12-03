"use client";

import { useState, type FormEvent } from "react";
import { Search } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type { SearchResponse } from "@/lib/types";
import { Alert, Skeleton } from "@/components/ui/misc";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";

export function SearchPanel({ repoId, onOpen }: { repoId: string; onOpen: (path: string, line: number, end: number) => void }) {
  const [q, setQ] = useState("");
  const [res, setRes] = useState<SearchResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run(e: FormEvent) {
    e.preventDefault();
    if (!q.trim()) return;
    setLoading(true);
    setError(null);
    try {
      setRes(await api.repos.search(repoId, { query: q.trim(), top_k: 12 }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Search failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="flex h-full flex-col">
      <form onSubmit={run} className="relative p-2" role="search" aria-label="Search code">
        <Search className="pointer-events-none absolute left-4 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" aria-hidden />
        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search code by meaning or name…" aria-label="Search query" className="h-8 pl-8 text-[13px]" />
      </form>
      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
        {error && <Alert variant="error">{error}</Alert>}
        {loading && <div className="space-y-2"><Skeleton className="h-14" /><Skeleton className="h-14" /></div>}
        {res && !loading && (
          <>
            <p className="mb-2 px-1 text-[11.5px] text-muted-foreground">
              Evidence: <strong className="text-foreground">{res.evidence}</strong> · {res.results.length} results{!res.embedding.semantic && " · keyword-weighted (local hash embeddings)"}
            </p>
            {res.results.length === 0 && <p className="px-1 text-[13px] text-muted-foreground">No matches.</p>}
            <ul className="space-y-1.5">
              {res.results.map((r) => (
                <li key={r.chunk_id}>
                  <button type="button" onClick={() => onOpen(r.file_path, r.start_line, r.end_line)} className="w-full rounded-md border bg-surface-2/40 p-2 text-left hover:border-input">
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate font-mono text-[12px]">{r.file_path}</span>
                      <Badge>{r.start_line}–{r.end_line}</Badge>
                    </div>
                    {r.symbol_name && <div className="mt-0.5 truncate text-[11.5px] text-primary">{r.symbol_kind} {r.symbol_name}</div>}
                    <pre className="mt-1 line-clamp-3 overflow-hidden whitespace-pre-wrap break-all font-mono text-[11px] text-muted-foreground">{r.content}</pre>
                  </button>
                </li>
              ))}
            </ul>
          </>
        )}
        {!res && !loading && !error && <p className="px-1 py-6 text-center text-[12.5px] text-muted-foreground">Hybrid search over indexed code: vector + keyword + symbol matching.</p>}
      </div>
    </div>
  );
}
