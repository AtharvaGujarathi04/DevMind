"use client";

import Link from "next/link";
import useSWR from "swr";
import { Bar, BarChart, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Activity, Boxes, Code2, FolderGit2, MessageSquare, Search } from "lucide-react";
import { api } from "@/lib/api";
import { formatNumber, LANGUAGE_COLOR, LANGUAGE_LABEL, timeAgo } from "@/lib/utils";
import { ConnectRepoForm } from "@/components/connect-repo-form";
import { RepoStatusBadge } from "@/components/status";
import { Alert, EmptyState, Skeleton } from "@/components/ui/misc";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

function Stat({ label, value, icon: Icon }: { label: string; value: number; icon: typeof Boxes }) {
  return (
    <Card>
      <CardContent className="flex items-center gap-3 p-4">
        <span className="flex size-9 items-center justify-center rounded-md bg-primary/10 text-primary"><Icon className="size-4" aria-hidden /></span>
        <div>
          <div className="text-xl font-semibold tabular-nums leading-tight">{formatNumber(value)}</div>
          <div className="text-[12px] text-muted-foreground">{label}</div>
        </div>
      </CardContent>
    </Card>
  );
}

const ACTIVITY_ICON = { conversation: MessageSquare, investigation: Search, indexing: Boxes } as const;

export default function DashboardPage() {
  const dash = useSWR("dashboard", () => api.account.dashboard());
  const repos = useSWR("repos", () => api.repos.list());

  const languages = Object.entries(dash.data?.languages ?? {}).map(([k, v]) => ({ key: k, name: LANGUAGE_LABEL[k] ?? k, files: v })).sort((a, b) => b.files - a.files).slice(0, 8);

  return (
    <div className="mx-auto max-w-6xl space-y-6 p-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Dashboard</h1>
        <p className="text-[13px] text-muted-foreground">Everything below is computed from your indexed repositories.</p>
      </div>

      {dash.error && <Alert variant="error">{dash.error.message}</Alert>}

      <section aria-label="Totals" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {dash.isLoading || !dash.data ? Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-[74px]" />) : (
          <>
            <Stat label="Repositories" value={dash.data.totals.repositories} icon={FolderGit2} />
            <Stat label="Indexed files" value={dash.data.totals.indexed_files} icon={Code2} />
            <Stat label="Symbols" value={dash.data.totals.symbols} icon={Boxes} />
            <Stat label="Code chunks" value={dash.data.totals.chunks} icon={Activity} />
          </>
        )}
      </section>

      <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader><CardTitle>Repositories</CardTitle><Link href="/repositories" className="text-[12px] text-primary hover:underline">View all</Link></CardHeader>
          <CardContent className="p-0">
            {repos.isLoading ? <Skeleton className="m-4 h-24" /> : repos.data && repos.data.length > 0 ? (
              <ul className="divide-y">
                {repos.data.slice(0, 6).map((r) => (
                  <li key={r.id}>
                    <Link href={`/repositories/${r.id}`} className="flex items-center justify-between gap-3 px-4 py-3 hover:bg-surface-2/50">
                      <div className="min-w-0">
                        <div className="truncate text-[13.5px] font-medium">{r.full_name}</div>
                        <div className="truncate text-[12px] text-muted-foreground">{r.description ?? "No description"}</div>
                      </div>
                      <div className="flex shrink-0 items-center gap-3 text-[12px] text-muted-foreground">
                        {r.status === "ready" && <span className="hidden tabular-nums sm:inline">{formatNumber(r.indexed_file_count)} files</span>}
                        <RepoStatusBadge status={r.status} truncated={r.is_truncated} />
                      </div>
                    </Link>
                  </li>
                ))}
              </ul>
            ) : (
              <EmptyState icon={<FolderGit2 />} title="Connect your first repository" description="Paste a public GitHub URL. DevMind will clone its tree, parse it and build the search index." action={<div className="w-[min(28rem,80vw)]"><ConnectRepoForm compact /></div>} />
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader><CardTitle>Languages (indexed files)</CardTitle></CardHeader>
          <CardContent>
            {languages.length === 0 ? (
              <p className="py-8 text-center text-[13px] text-muted-foreground">No indexed files yet.</p>
            ) : (
              <div className="h-56" role="img" aria-label={`Indexed files by language: ${languages.map((l) => `${l.name} ${l.files}`).join(", ")}`}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={languages} layout="vertical" margin={{ left: 8, right: 16 }}>
                    <XAxis type="number" hide />
                    <YAxis type="category" dataKey="name" width={80} tickLine={false} axisLine={false} tick={{ fill: "hsl(var(--muted-foreground))", fontSize: 12 }} />
                    <Tooltip cursor={{ fill: "hsl(var(--surface-2))" }} contentStyle={{ background: "hsl(var(--surface-2))", border: "1px solid hsl(var(--border))", borderRadius: 6, fontSize: 12 }} formatter={(v) => [`${v} files`, ""]} />
                    <Bar dataKey="files" radius={[0, 4, 4, 0]} barSize={14}>
                      {languages.map((l) => <Cell key={l.key} fill={LANGUAGE_COLOR[l.key] ?? "hsl(var(--primary))"} />)}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader><CardTitle>Recent activity</CardTitle></CardHeader>
        <CardContent className="p-0">
          {!dash.data ? <Skeleton className="m-4 h-16" /> : dash.data.recent_activity.length === 0 ? (
            <p className="px-4 py-8 text-center text-[13px] text-muted-foreground">No activity yet. Ask a question in chat or investigate an issue.</p>
          ) : (
            <ul className="divide-y">
              {dash.data.recent_activity.map((a) => {
                const Icon = ACTIVITY_ICON[a.type];
                const href = a.type === "conversation" ? `/repositories/${a.repository_id}/chat?c=${a.id}` : a.type === "investigation" ? `/repositories/${a.repository_id}/issues/${a.id}` : `/repositories/${a.repository_id}`;
                return (
                  <li key={`${a.type}-${a.id}`}>
                    <Link href={href} className="flex items-center gap-3 px-4 py-2.5 hover:bg-surface-2/50">
                      <Icon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                      <span className="min-w-0 flex-1 truncate text-[13px]">{a.title}</span>
                      <span className="hidden truncate text-[12px] text-muted-foreground sm:inline">{a.repository}</span>
                      <span className="shrink-0 text-[12px] text-muted-foreground">{timeAgo(a.at)}</span>
                    </Link>
                  </li>
                );
              })}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
