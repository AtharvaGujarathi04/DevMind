import { AlertTriangle, CheckCircle2, Loader2, XCircle } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import type { RepoStatus } from "@/lib/types";

export function RepoStatusBadge({ status, truncated }: { status: RepoStatus; truncated?: boolean }) {
  if (status === "ready")
    return truncated ? (
      <Badge variant="warning"><AlertTriangle className="size-3" />Partial</Badge>
    ) : (
      <Badge variant="success"><CheckCircle2 className="size-3" />Ready</Badge>
    );
  if (status === "failed") return <Badge variant="destructive"><XCircle className="size-3" />Failed</Badge>;
  return <Badge variant="primary"><Loader2 className="size-3 animate-spin" />{status === "pending" ? "Queued" : "Indexing"}</Badge>;
}
