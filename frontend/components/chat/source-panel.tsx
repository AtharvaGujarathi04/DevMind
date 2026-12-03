"use client";

import Link from "next/link";
import useSWR from "swr";
import { ExternalLink, X } from "lucide-react";
import { api } from "@/lib/api";
import type { Citation } from "@/lib/types";
import { CodeViewer } from "@/components/code-viewer";
import { Alert, Skeleton } from "@/components/ui/misc";
import { Button } from "@/components/ui/button";
import { shortSha } from "@/lib/utils";

export function SourcePanel({ repoId, citation, revealKey, onClose }: { repoId: string; citation: Citation | null; revealKey: number; onClose?: () => void }) {
  const { data, error, isLoading } = useSWR(citation ? ["file", repoId, citation.file_path] : null, () => api.repos.file(repoId, citation!.file_path));
  if (!citation)
    return <div className="flex h-full items-center justify-center p-6 text-center text-[13px] text-muted-foreground">Click a citation like <span className="mx-1 rounded border border-primary/40 bg-primary/10 px-1 font-mono text-[11px] text-primary">S1</span> to inspect the exact source lines here.</div>;
  const href = `/repositories/${repoId}?file=${encodeURIComponent(citation.file_path)}&line=${citation.start_line}&end=${citation.end_line}`;
  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 items-start justify-between gap-2 border-b px-3 py-2">
        <div className="min-w-0">
          <div className="truncate font-mono text-[12px]" title={citation.file_path}>{citation.file_path}</div>
          <div className="text-[11.5px] text-muted-foreground">
            {citation.ref} · lines {citation.start_line}–{citation.end_line}{citation.symbol_name ? ` · ${citation.symbol_kind} ${citation.symbol_name}` : ""}{citation.commit_sha ? ` · ${shortSha(citation.commit_sha)}` : ""}
          </div>
        </div>
        <div className="flex shrink-0 gap-1">
          <Button asChild variant="ghost" size="icon" aria-label="Open in explorer"><Link href={href}><ExternalLink /></Link></Button>
          {onClose && <Button variant="ghost" size="icon" onClick={onClose} aria-label="Close source panel"><X /></Button>}
        </div>
      </div>
      <div className="min-h-0 flex-1">
        {isLoading ? <Skeleton className="m-3 h-40" /> : error ? <div className="p-3"><Alert variant="error">{error.message}</Alert></div>
          : data?.content != null ? <CodeViewer value={data.content} language={data.language} path={data.path} highlight={{ start: citation.start_line, end: citation.end_line }} revealKey={revealKey} />
          : <div className="p-3"><Alert variant="warning">File content is not available.</Alert></div>}
      </div>
    </div>
  );
}
