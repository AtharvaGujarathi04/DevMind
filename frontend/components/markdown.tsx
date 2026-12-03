"use client";

import { memo, useMemo, type ReactNode } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import rehypeHighlight from "rehype-highlight";
import remarkGfm from "remark-gfm";
import { Check, Copy } from "lucide-react";
import { useState } from "react";
import type { Citation } from "@/lib/types";
import { cn } from "@/lib/utils";

/**
 * Turns `[S3]` / `[S1][S2]` references into markdown links (`#cite-S3`) — but only for refs that exist in `known`.
 * Unknown refs are left as plain text so the UI never renders a clickable citation that has no backing source.
 */
export function linkCitations(text: string, known: ReadonlySet<string>): string {
  return text.replace(/\[(S\d{1,3})\](?!\()/g, (m, ref: string) => (known.has(ref) ? `[${ref}](#cite-${ref})` : m));
}

export function CitationChip({ citation, active, onClick }: { citation: Citation; active?: boolean; onClick?: (c: Citation) => void }) {
  return (
    <button
      type="button"
      onClick={() => onClick?.(citation)}
      title={`${citation.file_path}:${citation.start_line}-${citation.end_line}${citation.symbol_name ? ` · ${citation.symbol_name}` : ""}`}
      aria-label={`Source ${citation.ref}: ${citation.file_path} lines ${citation.start_line} to ${citation.end_line}`}
      className={cn("mx-0.5 inline-flex h-[18px] items-center rounded border px-1 align-baseline font-mono text-[10.5px] font-medium leading-none transition-colors",
        active ? "border-primary bg-primary text-primary-foreground" : "border-primary/40 bg-primary/10 text-primary hover:bg-primary/20")}
    >
      {citation.ref}
    </button>
  );
}

function CodeBlock({ children }: { children?: ReactNode }) {
  const [copied, setCopied] = useState(false);
  const text = extractText(children);
  return (
    <div className="group relative">
      <button type="button" aria-label="Copy code" onClick={() => { void navigator.clipboard?.writeText(text); setCopied(true); setTimeout(() => setCopied(false), 1500); }}
        className="absolute right-2 top-2 rounded border bg-surface-2 p-1 text-muted-foreground opacity-0 transition-opacity hover:text-foreground focus:opacity-100 group-hover:opacity-100">
        {copied ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
      </button>
      <pre>{children}</pre>
    </div>
  );
}

function extractText(node: ReactNode): string {
  if (typeof node === "string") return node;
  if (Array.isArray(node)) return node.map(extractText).join("");
  if (node && typeof node === "object" && "props" in node) return extractText((node as { props: { children?: ReactNode } }).props.children);
  return "";
}

interface Props {
  content: string;
  citations: Citation[];
  activeRef?: string | null;
  onCitationClick?: (c: Citation) => void;
}

export const Markdown = memo(function Markdown({ content, citations, activeRef, onCitationClick }: Props) {
  const byRef = useMemo(() => new Map(citations.map((c) => [c.ref, c])), [citations]);
  const text = useMemo(() => linkCitations(content, new Set(byRef.keys())), [content, byRef]);
  const components: Components = useMemo(() => ({
    a: ({ href, children, ...rest }) => {
      if (href?.startsWith("#cite-")) {
        const c = byRef.get(href.slice(6));
        if (c) return <CitationChip citation={c} active={activeRef === c.ref} onClick={onCitationClick} />;
      }
      return <a href={href} target="_blank" rel="noopener noreferrer" {...rest}>{children}</a>;
    },
    pre: ({ children }) => <CodeBlock>{children}</CodeBlock>,
  }), [byRef, activeRef, onCitationClick]);

  return (
    <div className="prose-dm">
      <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[[rehypeHighlight, { detect: false, ignoreMissing: true }]]} components={components}
        urlTransform={(url) => (url.startsWith("#cite-") || /^https?:/i.test(url) ? url : "")}>
        {text}
      </ReactMarkdown>
    </div>
  );
});
