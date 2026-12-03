"use client";

import { Suspense, useCallback, useMemo, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import useSWR from "swr";
import { Files, Search as SearchIcon } from "lucide-react";
import { api } from "@/lib/api";
import { useRepoContext } from "@/lib/use-repo";
import { filterFiles } from "@/lib/file-tree";
import { cn } from "@/lib/utils";
import { CodeViewer } from "@/components/code-viewer";
import { ContextPanel } from "@/components/explorer/context-panel";
import { FileTree } from "@/components/explorer/file-tree";
import { SearchPanel } from "@/components/explorer/search-panel";
import { Alert, EmptyState, Skeleton } from "@/components/ui/misc";
import { Input } from "@/components/ui/input";

function Explorer() {
  const repo = useRepoContext();
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const file = params.get("file");
  const line = Number(params.get("line")) || null;
  const endLine = Number(params.get("end")) || line;
  const [panel, setPanel] = useState<"files" | "search">("files");
  const [filter, setFilter] = useState("");
  const [revealKey, setRevealKey] = useState(0);

  const tree = useSWR(["tree", repo.id, repo.last_indexed_at], () => api.repos.tree(repo.id));
  const detail = useSWR(file ? ["file", repo.id, file, repo.last_indexed_at] : null, () => api.repos.file(repo.id, file!));

  const open = useCallback((path: string, ln?: number, end?: number) => {
    const sp = new URLSearchParams();
    sp.set("file", path);
    if (ln) { sp.set("line", String(ln)); sp.set("end", String(end ?? ln)); }
    router.replace(`${pathname}?${sp.toString()}`, { scroll: false });
    setRevealKey((k) => k + 1);
  }, [pathname, router]);

  const visible = useMemo(() => filterFiles(tree.data ?? [], filter), [tree.data, filter]);

  return (
    <div className="grid h-full min-h-0 grid-cols-1 md:grid-cols-[17rem_minmax(0,1fr)] xl:grid-cols-[17rem_minmax(0,1fr)_17rem]">
      <aside className="flex min-h-0 flex-col border-r bg-surface max-md:max-h-64" aria-label="Files and search">
        <div className="flex shrink-0 border-b">
          {([["files", Files, "Files"], ["search", SearchIcon, "Search"]] as const).map(([k, Icon, label]) => (
            <button key={k} type="button" onClick={() => setPanel(k)} aria-pressed={panel === k}
              className={cn("flex flex-1 items-center justify-center gap-1.5 py-2 text-[12.5px] font-medium", panel === k ? "border-b-2 border-primary text-foreground" : "text-muted-foreground hover:text-foreground")}>
              <Icon className="size-3.5" aria-hidden />{label}
            </button>
          ))}
        </div>
        {panel === "files" ? (
          <>
            <div className="shrink-0 p-2"><Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter files…" aria-label="Filter files" className="h-8 text-[13px]" /></div>
            <div className="min-h-0 flex-1 overflow-y-auto">
              {tree.isLoading ? <div className="space-y-1.5 p-3">{Array.from({ length: 8 }).map((_, i) => <Skeleton key={i} className="h-4" />)}</div>
                : tree.error ? <div className="p-2"><Alert variant="error">{tree.error.message}</Alert></div>
                : visible.length === 0 ? <p className="p-3 text-[13px] text-muted-foreground">No files match.</p>
                : <FileTree files={visible} selected={file} onSelect={(p) => open(p)} expandAll={!!filter.trim()} />}
            </div>
          </>
        ) : (
          <SearchPanel repoId={repo.id} onOpen={(p, s, e) => open(p, s, e)} />
        )}
      </aside>

      <section className="flex min-h-0 min-w-0 flex-col" aria-label="Code viewer">
        {!file ? (
          <EmptyState icon={<Files />} title="Select a file" description="Browse the tree, or search by meaning. Indexed files show their symbols on the right; skipped files are dimmed with the reason." />
        ) : detail.isLoading ? <Skeleton className="m-4 h-64" />
          : detail.error ? <div className="p-4"><Alert variant="error" title="Could not open file">{detail.error.message}</Alert></div>
          : detail.data && detail.data.content === null ? (
            <div className="p-4"><Alert variant="warning" title="File not indexed">{detail.data.path} was skipped: {detail.data.skip_reason ?? detail.data.status}. DevMind does not store content for skipped files.</Alert></div>
          ) : detail.data ? (
            <>
              <div className="flex shrink-0 items-center gap-2 border-b bg-surface px-3 py-1.5 font-mono text-[12px] text-muted-foreground">
                <span className="truncate text-foreground" title={detail.data.path}>{detail.data.path}</span>
                {line && <span className="shrink-0 text-primary">L{line}{endLine && endLine !== line ? `–${endLine}` : ""}</span>}
              </div>
              <div className="min-h-0 flex-1"><CodeViewer value={detail.data.content ?? ""} language={detail.data.language} path={detail.data.path} highlight={line ? { start: line, end: endLine ?? line } : null} revealKey={revealKey} /></div>
            </>
          ) : null}
      </section>

      <aside className="hidden min-h-0 border-l bg-surface xl:block" aria-label="File context">
        <ContextPanel repoId={repo.id} file={detail.data} activeLine={line} onJump={(s, e) => file && open(file, s, e)} />
      </aside>
    </div>
  );
}

export default function ExplorerPage() {
  return <Suspense fallback={<Skeleton className="m-4 h-64" />}><Explorer /></Suspense>;
}
