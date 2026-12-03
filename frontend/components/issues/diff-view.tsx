import { cn } from "@/lib/utils";

/** Renders a unified diff with +/- colouring. Pure presentation; the diff text comes from the server. */
export function DiffView({ diff }: { diff: string }) {
  const lines = diff.replace(/\n$/, "").split("\n");
  return (
    <pre className="overflow-x-auto rounded-md border bg-background py-2 font-mono text-[12px] leading-[1.55]" aria-label="Unified diff" data-testid="diff">
      {lines.map((l, i) => {
        const kind = l.startsWith("+++") || l.startsWith("---") ? "meta" : l.startsWith("@@") ? "hunk" : l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : "ctx";
        return (
          <div key={i} data-kind={kind} className={cn("whitespace-pre px-3",
            kind === "add" && "bg-success/10 text-success", kind === "del" && "bg-destructive/10 text-destructive", kind === "hunk" && "text-primary", kind === "meta" && "text-muted-foreground", kind === "ctx" && "text-foreground/80")}>
            {l || " "}
          </div>
        );
      })}
    </pre>
  );
}
