"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import useSWR, { mutate } from "swr";
import { FolderGit2, RefreshCw, Star, Trash2 } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { formatNumber, LANGUAGE_LABEL, timeAgo } from "@/lib/utils";
import { ConnectRepoForm } from "@/components/connect-repo-form";
import { RepoStatusBadge } from "@/components/status";
import { Alert, EmptyState, Skeleton } from "@/components/ui/misc";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import type { Repository } from "@/lib/types";

function RepositoriesInner() {
  const params = useSearchParams();
  const { data, error, isLoading } = useSWR("repos", () => api.repos.list(), { refreshInterval: (d) => (d?.some((r) => r.status === "pending" || r.status === "indexing") ? 2000 : 0) });
  const [toDelete, setToDelete] = useState<Repository | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  async function confirmDelete() {
    if (!toDelete) return;
    setDeleting(true);
    setActionError(null);
    try {
      await api.repos.remove(toDelete.id);
      await Promise.all([mutate("repos"), mutate("dashboard")]);
      setToDelete(null);
    } catch (e) {
      setActionError(e instanceof ApiError ? e.message : "Delete failed.");
    } finally {
      setDeleting(false);
    }
  }

  async function reindex(r: Repository) {
    setActionError(null);
    try {
      await api.repos.reindex(r.id);
      await mutate("repos");
    } catch (e) {
      setActionError(e instanceof ApiError ? e.message : "Re-index failed.");
    }
  }

  return (
    <div className="mx-auto max-w-5xl space-y-6 p-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Repositories</h1>
        <p className="text-[13px] text-muted-foreground">Public GitHub repositories only. Indexing runs in the background.</p>
      </div>

      <Card>
        <CardContent className="space-y-2">
          <div className="text-[13px] font-medium">Connect a repository</div>
          <ConnectRepoForm />
          {params.get("connect") && <p className="text-[12px] text-muted-foreground">Example: https://github.com/expressjs/express</p>}
        </CardContent>
      </Card>

      {error && <Alert variant="error">{error.message}</Alert>}
      {actionError && <Alert variant="error">{actionError}</Alert>}

      {isLoading ? (
        <div className="space-y-2"><Skeleton className="h-20" /><Skeleton className="h-20" /></div>
      ) : data && data.length === 0 ? (
        <Card><EmptyState icon={<FolderGit2 />} title="No repositories yet" description="Connect a public GitHub repository above to start asking questions about its code." /></Card>
      ) : (
        <ul className="space-y-2" aria-label="Connected repositories">
          {data?.map((r) => (
            <li key={r.id}>
              <Card className="transition-colors hover:border-input">
                <CardContent className="flex items-center gap-4 p-4">
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <Link href={`/repositories/${r.id}`} className="truncate text-[14px] font-semibold hover:underline">{r.full_name}</Link>
                      <RepoStatusBadge status={r.status} truncated={r.is_truncated} />
                    </div>
                    <p className="mt-0.5 truncate text-[12.5px] text-muted-foreground">{r.status === "failed" ? r.status_message : r.description ?? "No description"}</p>
                    <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px] text-muted-foreground">
                      {r.primary_language && <span>{LANGUAGE_LABEL[r.primary_language.toLowerCase()] ?? r.primary_language}</span>}
                      {r.stars !== null && <span className="inline-flex items-center gap-1"><Star className="size-3" aria-hidden />{formatNumber(r.stars)}</span>}
                      {r.status === "ready" && <span>{formatNumber(r.indexed_file_count)} files · {formatNumber(r.chunk_count)} chunks</span>}
                      <span>{r.last_indexed_at ? `Indexed ${timeAgo(r.last_indexed_at)}` : `Connected ${timeAgo(r.created_at)}`}</span>
                    </div>
                  </div>
                  <div className="flex shrink-0 gap-1">
                    <Button variant="ghost" size="icon" aria-label={`Re-index ${r.full_name}`} title="Re-index" disabled={r.status === "pending" || r.status === "indexing"} onClick={() => void reindex(r)}><RefreshCw /></Button>
                    <Button variant="ghost" size="icon" aria-label={`Delete ${r.full_name}`} title="Delete" onClick={() => setToDelete(r)}><Trash2 /></Button>
                  </div>
                </CardContent>
              </Card>
            </li>
          ))}
        </ul>
      )}

      <Dialog open={!!toDelete} onOpenChange={(o) => !o && setToDelete(null)}>
        <DialogContent>
          <DialogTitle>Delete repository?</DialogTitle>
          <DialogDescription>
            This removes <strong>{toDelete?.full_name}</strong> from DevMind along with its index, conversations and investigations. The GitHub repository itself is untouched.
          </DialogDescription>
          <div className="mt-4 flex justify-end gap-2">
            <DialogClose asChild><Button variant="secondary">Cancel</Button></DialogClose>
            <Button variant="destructive" loading={deleting} onClick={() => void confirmDelete()}>Delete</Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}

export default function RepositoriesPage() {
  return <Suspense fallback={null}><RepositoriesInner /></Suspense>;
}
