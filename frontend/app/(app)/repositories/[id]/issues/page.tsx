"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import useSWR, { mutate } from "swr";
import { Bug, ExternalLink, MessageCircle, Search } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { parseIssueInput } from "@/lib/issues";
import { useRepoContext } from "@/lib/use-repo";
import { timeAgo } from "@/lib/utils";
import { Alert, EmptyState, Skeleton } from "@/components/ui/misc";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";

const STATUS_VARIANT = { running: "primary", completed: "success", failed: "destructive" } as const;

export default function IssuesPage() {
  const repo = useRepoContext();
  const router = useRouter();
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState<number | "input" | null>(null);

  const issues = useSWR(["issues", repo.id], () => api.repos.issues(repo.id), { shouldRetryOnError: false });
  const past = useSWR(["investigations", repo.id], () => api.investigations.list(repo.id));

  async function start(body: { issue_number?: number; issue_url?: string }, key: number | "input") {
    setError(null);
    setStarting(key);
    try {
      const inv = await api.investigations.start(repo.id, body);
      await mutate(["investigations", repo.id]);
      router.push(`/repositories/${repo.id}/issues/${inv.id}`);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not start the investigation.");
      setStarting(null);
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    const body = parseIssueInput(value);
    if (!body) { setError("Enter an issue number (e.g. 123) or a GitHub issue URL for this repository."); return; }
    void start(body, "input");
  }

  return (
    <div className="mx-auto h-full max-w-5xl space-y-5 overflow-y-auto p-6">
      <div>
        <h2 className="text-lg font-semibold tracking-tight">Investigate an issue</h2>
        <p className="text-[13px] text-muted-foreground">DevMind reads the issue, retrieves related code and produces an evidence-backed report. Root causes are hypotheses, patches are proposals only — nothing is applied or executed.</p>
      </div>

      <Card>
        <CardContent>
          <form onSubmit={submit} className="space-y-2" aria-label="Investigate issue">
            <div className="flex gap-2">
              <Input value={value} onChange={(e) => setValue(e.target.value)} placeholder={`Issue number or URL, e.g. https://github.com/${repo.full_name}/issues/123`} aria-label="Issue number or URL" aria-invalid={!!error} />
              <Button type="submit" loading={starting === "input"} disabled={starting !== null && starting !== "input"}><Search />Investigate</Button>
            </div>
            {error && <Alert variant="error">{error}</Alert>}
          </form>
        </CardContent>
      </Card>

      <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader><CardTitle>Open issues on GitHub</CardTitle></CardHeader>
          <CardContent className="p-0">
            {issues.isLoading ? <Skeleton className="m-4 h-24" /> : issues.error ? <div className="p-4"><Alert variant="warning" title="Could not load issues">{issues.error.message} You can still paste an issue number or URL above.</Alert></div>
              : issues.data?.length === 0 ? <EmptyState icon={<Bug />} title="No open issues" description="This repository has no open issues (pull requests are excluded)." />
              : (
                <ul className="divide-y">
                  {issues.data?.map((i) => (
                    <li key={i.number} className="flex items-center gap-3 px-4 py-2.5">
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-[13px] font-medium"><span className="text-muted-foreground">#{i.number}</span> {i.title}</div>
                        <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11.5px] text-muted-foreground">
                          {i.labels.slice(0, 3).map((l) => <Badge key={l}>{l}</Badge>)}
                          <span className="inline-flex items-center gap-0.5"><MessageCircle className="size-3" aria-hidden />{i.comments}</span>
                          <span>{timeAgo(i.updated_at)}</span>
                          <a href={i.url} target="_blank" rel="noopener noreferrer" aria-label={`Open issue ${i.number} on GitHub`} className="hover:text-foreground"><ExternalLink className="size-3" /></a>
                        </div>
                      </div>
                      <Button size="sm" variant="secondary" loading={starting === i.number} disabled={starting !== null && starting !== i.number} onClick={() => void start({ issue_number: i.number }, i.number)}>Investigate</Button>
                    </li>
                  ))}
                </ul>
              )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader><CardTitle>Past investigations</CardTitle></CardHeader>
          <CardContent className="p-0">
            {past.isLoading ? <Skeleton className="m-4 h-24" /> : past.data?.length === 0 ? <p className="px-4 py-8 text-center text-[13px] text-muted-foreground">No investigations yet.</p> : (
              <ul className="divide-y">
                {past.data?.map((i) => (
                  <li key={i.id}>
                    <Link href={`/repositories/${repo.id}/issues/${i.id}`} className="flex items-center gap-3 px-4 py-2.5 hover:bg-surface-2/50">
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-[13px] font-medium"><span className="text-muted-foreground">#{i.issue_number}</span> {i.issue_title}</div>
                        <div className="text-[11.5px] text-muted-foreground">{timeAgo(i.created_at)}{i.report ? ` · ${i.report.overall_confidence} confidence` : ""}</div>
                      </div>
                      <Badge variant={STATUS_VARIANT[i.status]}>{i.status}</Badge>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
