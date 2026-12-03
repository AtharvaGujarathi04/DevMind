"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import useSWR from "swr";
import { ArrowLeft, CheckCircle2, ExternalLink, Loader2, ShieldAlert, XCircle } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { timeAgo } from "@/lib/utils";
import type { Investigation } from "@/lib/types";
import { ReportView } from "@/components/issues/report-view";
import { Alert, Skeleton } from "@/components/ui/misc";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export default function InvestigationPage() {
  const { id, invId } = useParams<{ id: string; invId: string }>();
  const { data: inv, error, isLoading } = useSWR<Investigation, ApiError>(["investigation", invId], () => api.investigations.get(invId), {
    refreshInterval: (d) => (d && d.status === "running" ? 1500 : 0), shouldRetryOnError: false,
  });

  return (
    <div className="mx-auto h-full max-w-5xl space-y-4 overflow-y-auto p-6">
      <Link href={`/repositories/${id}/issues`} className="inline-flex items-center gap-1 text-[12.5px] text-muted-foreground hover:text-foreground"><ArrowLeft className="size-3.5" />All issues</Link>
      {isLoading && <Skeleton className="h-40" />}
      {error && <Alert variant="error" title="Could not load investigation">{error.message}</Alert>}
      {inv && (
        <>
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-lg font-semibold tracking-tight"><span className="text-muted-foreground">#{inv.issue_number}</span> {inv.issue_title}</h2>
              <a href={inv.issue_url} target="_blank" rel="noopener noreferrer" aria-label="Open issue on GitHub" className="text-muted-foreground hover:text-foreground"><ExternalLink className="size-3.5" /></a>
            </div>
            <div className="flex flex-wrap items-center gap-1.5 text-[12px] text-muted-foreground">
              {inv.issue_snapshot.labels?.map((l) => <Badge key={l}>{l}</Badge>)}
              <span>Started {timeAgo(inv.created_at)}</span>
              {inv.commit_sha && <span>· commit {inv.commit_sha.slice(0, 7)}</span>}
            </div>
          </div>

          {inv.issue_snapshot.injection_suspected && <Alert variant="warning" title="Possible prompt injection in issue text"><span className="inline-flex items-center gap-1"><ShieldAlert className="size-3.5" />The issue contains text that looks like instructions to an AI. It was treated strictly as data.</span></Alert>}

          <Card>
            <CardHeader><CardTitle>Progress</CardTitle><Badge variant={inv.status === "completed" ? "success" : inv.status === "failed" ? "destructive" : "primary"}>{inv.status}</Badge></CardHeader>
            <CardContent>
              <ol className="space-y-2" aria-label="Investigation steps">
                {inv.steps.map((s) => (
                  <li key={s.name} className="flex items-start gap-2 text-[13px]">
                    {s.status === "done" ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success" aria-label="done" />
                      : s.status === "failed" ? <XCircle className="mt-0.5 size-4 shrink-0 text-destructive" aria-label="failed" />
                      : <Loader2 className="mt-0.5 size-4 shrink-0 animate-spin text-primary" aria-label="running" />}
                    <div><div>{s.label}</div>{s.detail && <div className="text-[12px] text-muted-foreground">{s.detail}</div>}</div>
                  </li>
                ))}
                {inv.steps.length === 0 && <li className="text-[13px] text-muted-foreground">Starting…</li>}
              </ol>
            </CardContent>
          </Card>

          {inv.status === "failed" && <Alert variant="error" title="Investigation failed">{inv.error ?? "Unknown error"}</Alert>}
          {inv.report && <ReportView repoId={id} report={inv.report} />}
        </>
      )}
    </div>
  );
}
