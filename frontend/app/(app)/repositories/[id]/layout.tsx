"use client";

import Link from "next/link";
import { useParams, usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { mutate } from "swr";
import { AlertTriangle, Bug, Code2, ExternalLink, MessageSquare, RefreshCw } from "lucide-react";
import { api } from "@/lib/api";
import { cn, formatNumber, shortSha, timeAgo } from "@/lib/utils";
import { RepoContext, useLatestJob, useRepository } from "@/lib/use-repo";
import { RepoStatusBadge } from "@/components/status";
import { Alert, Progress, Skeleton } from "@/components/ui/misc";
import { Button } from "@/components/ui/button";

const PHASE_LABEL: Record<string, string> = {
  queued: "Queued", metadata: "Reading repository metadata", tree: "Listing files", indexing: "Downloading, parsing and embedding files", finalizing: "Finalizing", done: "Done",
};

export default function RepoLayout({ children }: { children: ReactNode }) {
  const { id } = useParams<{ id: string }>();
  const pathname = usePathname();
  const { data: repo, error, isLoading } = useRepository(id);
  const indexing = repo?.status === "pending" || repo?.status === "indexing";
  const { data: job } = useLatestJob(id, !!indexing);

  const [cancelling, setCancelling] = useState(false);
  const [cancelError, setCancelError] = useState<string | null>(null);
  async function cancelIndexing() {
    setCancelling(true);
    setCancelError(null);
    try {
      await api.repos.cancel(id);
      await mutate(["repo", id]);
    } catch (e) {
      setCancelError(e instanceof Error ? e.message : "Could not cancel");
    } finally {
      setCancelling(false);
    }
  }

  // refresh sidebar/list caches when indexing completes
  useEffect(() => {
    if (repo?.status === "ready" || repo?.status === "failed") void mutate("repos");
  }, [repo?.status]);

  if (isLoading) return <div className="space-y-3 p-6"><Skeleton className="h-8 w-64" /><Skeleton className="h-64" /></div>;
  if (error || !repo)
    return (
      <div className="mx-auto max-w-lg p-6">
        <Alert variant="error" title={error?.status === 404 ? "Repository not found" : "Could not load repository"}>{error?.message ?? "Unknown error"}</Alert>
        <Button asChild variant="secondary" className="mt-4"><Link href="/repositories">Back to repositories</Link></Button>
      </div>
    );

  const base = `/repositories/${repo.id}`;
  const tabs = [
    { href: base, label: "Explorer", icon: Code2, match: (p: string) => p === base },
    { href: `${base}/chat`, label: "Chat", icon: MessageSquare, match: (p: string) => p.startsWith(`${base}/chat`) },
    { href: `${base}/issues`, label: "Issues", icon: Bug, match: (p: string) => p.startsWith(`${base}/issues`) },
  ];
  const ready = repo.status === "ready";

  return (
    <RepoContext.Provider value={repo}>
      <div className="flex h-full min-h-0 flex-col">
        <div className="shrink-0 border-b bg-surface px-4 pt-3">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <h1 className="text-[15px] font-semibold tracking-tight">{repo.full_name}</h1>
            <RepoStatusBadge status={repo.status} truncated={repo.is_truncated} />
            <a href={repo.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-[12px] text-muted-foreground hover:text-foreground" aria-label="Open on GitHub"><ExternalLink className="size-3" />GitHub</a>
            <span className="text-[12px] text-muted-foreground">{repo.default_branch}{repo.head_sha ? ` @ ${shortSha(repo.head_sha)}` : ""}</span>
            {ready && <span className="text-[12px] text-muted-foreground">{formatNumber(repo.indexed_file_count)} files · {formatNumber(repo.symbol_count)} symbols · {formatNumber(repo.chunk_count)} chunks · indexed {timeAgo(repo.last_indexed_at)}</span>}
            {ready && repo.embedding_model && (
              <span title={repo.embedding_model} className={cn("inline-flex items-center rounded border px-1.5 py-0.5 text-[11px]", repo.embedding_semantic === false ? "border-warning/40 text-warning" : "text-muted-foreground")}>
                {repo.embedding_semantic === true ? "Semantic: yes" : repo.embedding_semantic === false ? "Semantic: no (lexical dev embeddings)" : "Semantic: unknown"} · {repo.embedding_model.split("/").pop()}
              </span>
            )}
            {ready && (
              <Button variant="ghost" size="sm" className="ml-auto h-7" onClick={async () => { await api.repos.reindex(repo.id); await mutate(["repo", repo.id]); }}><RefreshCw />Re-index</Button>
            )}
          </div>
          <nav aria-label="Repository sections" className="mt-2 flex gap-1">
            {tabs.map(({ href, label, icon: Icon, match }) => {
              const active = match(pathname);
              return (
                <Link key={href} href={href} aria-current={active ? "page" : undefined}
                  className={cn("-mb-px inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-[13px] font-medium transition-colors", active ? "border-primary text-foreground" : "border-transparent text-muted-foreground hover:text-foreground")}>
                  <Icon className="size-3.5" aria-hidden />{label}
                </Link>
              );
            })}
          </nav>
        </div>

        {indexing && (
          <div className="shrink-0 border-b bg-primary/5 px-4 py-3" role="status" aria-live="polite">
            <div className="mb-1.5 flex items-center justify-between text-[12.5px]">
              <span className="font-medium">{job ? PHASE_LABEL[job.phase] ?? job.phase : "Starting indexing"}…</span>
              {job && job.files_total > 0 && <span className="tabular-nums text-muted-foreground">{job.files_done}/{job.files_total} files{job.chunks_total > 0 ? ` · ${job.chunks_embedded + job.chunks_reused}/${job.chunks_total} chunks` : ""}</span>}
            </div>
            <Progress value={job?.progress_ratio ?? 0} label="Indexing progress" />
            <div className="mt-2 flex items-center gap-2">
              <Button size="sm" variant="secondary" className="h-7" disabled={cancelling} onClick={cancelIndexing}>{cancelling ? "Cancelling…" : "Cancel indexing"}</Button>
              {cancelError && <span role="alert" className="text-[12px] text-destructive">{cancelError}</span>}
            </div>
          </div>
        )}
        {repo.status === "failed" && (
          <div className="shrink-0 border-b px-4 py-3"><Alert variant="error" title="Indexing failed">{repo.status_message ?? "Unknown error"} Use Re-index to try again.</Alert>
            <Button size="sm" variant="secondary" className="mt-2" onClick={async () => { await api.repos.reindex(repo.id); await mutate(["repo", repo.id]); }}><RefreshCw />Re-index</Button></div>
        )}
        {ready && repo.is_truncated && (
          <div className="flex shrink-0 items-start gap-2 border-b bg-warning/5 px-4 py-2 text-[12.5px] text-warning"><AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden />
            <span>Partial index: this repository exceeded the configured limits ({repo.status_message ?? "limits reached"}). Answers only reflect the {formatNumber(repo.indexed_file_count)} indexed files.</span></div>
        )}

        <div className="min-h-0 flex-1">
          {ready ? children : <NotReadyPlaceholder indexing={!!indexing} />}
        </div>
      </div>
    </RepoContext.Provider>
  );
}

function NotReadyPlaceholder({ indexing }: { indexing: boolean }) {
  return (
    <div className="flex h-full items-center justify-center p-6 text-center text-[13px] text-muted-foreground">
      {indexing ? "The repository is being indexed. This page unlocks automatically when it is ready." : "This repository has no usable index. Re-index it to continue."}
    </div>
  );
}
