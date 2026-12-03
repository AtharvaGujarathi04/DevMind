import { cn } from "@/lib/utils";

export function Logo({ className, withWord = true }: { className?: string; withWord?: boolean }) {
  return (
    <span className={cn("inline-flex items-center gap-2 font-semibold tracking-tight", className)}>
      <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden>
        <rect x="1.5" y="1.5" width="21" height="21" rx="6" className="fill-primary/15 stroke-primary" strokeWidth="1.5" />
        <path d="M7.5 15.5V8.5l4.5 5 4.5-5v7" className="stroke-primary" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      {withWord && <span>DevMind</span>}
    </span>
  );
}
