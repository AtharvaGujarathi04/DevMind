"use client";

import { Suspense, useCallback, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import useSWR from "swr";
import { MessageSquarePlus, Send, Square, Trash2, PanelRightClose } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { streamChat, type ChatFinal } from "@/lib/sse";
import { useRepoContext } from "@/lib/use-repo";
import { mergeByRef, timeAgo } from "@/lib/utils";
import type { Citation, Message } from "@/lib/types";
import { MessageView, type ChatMessage } from "@/components/chat/message";
import { SourcePanel } from "@/components/chat/source-panel";
import { Alert, Skeleton } from "@/components/ui/misc";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";

const STARTERS = [
  "Give me an overview of the architecture of this repository.",
  "Where is the main entry point and how does a request flow through it?",
  "How is error handling implemented?",
  "Which modules are the most central, and what do they depend on?",
];

const STAGES: Record<string, string> = { retrieving: "Searching the codebase…", generating: "Writing the answer…", analyzing: "Analyzing the question…" };

function toChatMessage(m: Message): ChatMessage {
  return { id: m.id, role: m.role, content: m.content, sources: m.sources ?? [], retrieved: mergeByRef(m.sources, m.meta?.retrieved_sources), meta: m.meta ?? {}, error: m.meta?.error };
}

function ChatInner() {
  const repo = useRepoContext();
  const router = useRouter();
  const params = useSearchParams();
  const convParam = params.get("c");
  const prefill = params.get("q");

  const [conversationId, setConversationId] = useState<string | null>(convParam);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState(prefill ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [active, setActive] = useState<Citation | null>(null);
  const [revealKey, setRevealKey] = useState(0);
  const [showSource, setShowSource] = useState(true);
  const [dialogOpen, setDialogOpen] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  const convs = useSWR(["convs", repo.id], () => api.chat.conversations(repo.id));

  // load a persisted conversation when ?c= changes (but not while we are streaming into it)
  useEffect(() => {
    if (busy) return;
    if (!convParam) { if (conversationId && !messages.length) setConversationId(null); return; }
    if (convParam === conversationId && messages.length) return;
    let cancelled = false;
    api.chat.get(convParam).then((d) => {
      if (cancelled) return;
      setConversationId(d.id);
      setMessages(d.messages.map(toChatMessage));
      setActive(null);
    }).catch((e) => { if (!cancelled) setError(e instanceof ApiError ? e.message : "Could not load the conversation."); });
    return () => { cancelled = true; };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [convParam]);

  useEffect(() => { bottomRef.current?.scrollIntoView({ block: "end" }); }, [messages]);
  useEffect(() => () => abortRef.current?.abort(), []);

  const select = useCallback((c: Citation) => {
    setActive(c); setRevealKey((k) => k + 1); setShowSource(true);
    // the side panel only exists from the xl breakpoint up; on narrower screens show the source in a dialog
    if (typeof window !== "undefined" && window.innerWidth < 1280) setDialogOpen(true);
  }, []);

  async function send(text: string) {
    const content = text.trim();
    if (!content || busy) return;
    setError(null);
    setBusy(true);
    setInput("");
    const uid = `u-${Date.now()}`;
    const aid = `a-${Date.now()}`;
    setMessages((prev) => [...prev, { id: uid, role: "user", content, sources: [], retrieved: [], meta: {} }, { id: aid, role: "assistant", content: "", sources: [], retrieved: [], meta: {}, streaming: true, status: "Starting…" }]);
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    const patch = (fn: (m: ChatMessage) => ChatMessage) => setMessages((prev) => prev.map((m) => (m.id === aid ? fn(m) : m)));
    let final: ChatFinal | null = null;
    try {
      await streamChat(repo.id, { content, conversation_id: conversationId ?? undefined }, {
        onStatus: (s) => patch((m) => ({ ...m, status: STAGES[s] ?? s })),
        onSources: (sources) => patch((m) => ({ ...m, retrieved: sources })),
        onToken: (t) => patch((m) => ({ ...m, content: m.content + t })),
        onFinal: (f) => { final = f; },
      }, ctrl.signal);
      if (!final) throw new ApiError(502, "incomplete", "The response ended before an answer was produced.");
      const f: ChatFinal = final;
      patch((m) => ({ ...m, streaming: false, content: f.answer, sources: f.citations, retrieved: mergeByRef(f.citations, f.retrieved_sources),
        meta: { warnings: f.warnings, confidence: f.confidence, evidence: f.evidence, insufficient_evidence: f.insufficient_evidence, meta: f.meta } }));
      if (f.citations[0]) { setActive(f.citations[0]); setRevealKey((k) => k + 1); }
      if (!conversationId) {
        setConversationId(f.conversation_id);
        router.replace(`/repositories/${repo.id}/chat?c=${f.conversation_id}`, { scroll: false });
      }
      void convs.mutate();
    } catch (e) {
      const aborted = (e as Error).name === "AbortError";
      const msg = aborted ? "Generation stopped." : e instanceof ApiError ? e.message : "Something went wrong while generating the answer.";
      patch((m) => ({ ...m, streaming: false, error: m.content && aborted ? undefined : msg }));
      if (!aborted) setInput(content);
    } finally {
      setBusy(false);
      abortRef.current = null;
    }
  }

  function newChat() {
    abortRef.current?.abort();
    setMessages([]); setConversationId(null); setActive(null); setError(null);
    router.replace(`/repositories/${repo.id}/chat`, { scroll: false });
  }

  async function deleteConv(id: string) {
    try {
      await api.chat.remove(id);
      await convs.mutate();
      if (id === conversationId) newChat();
    } catch (e) { setError(e instanceof ApiError ? e.message : "Delete failed."); }
  }

  function onSubmit(e: FormEvent) { e.preventDefault(); void send(input); }
  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(input); } }

  return (
    <div className="grid h-full min-h-0 grid-cols-1 md:grid-cols-[15rem_minmax(0,1fr)] xl:grid-cols-[15rem_minmax(0,1fr)_minmax(22rem,34%)]">
      <aside className="hidden min-h-0 flex-col border-r bg-surface md:flex" aria-label="Conversations">
        <div className="p-2"><Button variant="secondary" size="sm" className="w-full" onClick={newChat}><MessageSquarePlus />New chat</Button></div>
        <div className="min-h-0 flex-1 space-y-0.5 overflow-y-auto px-2 pb-2">
          {convs.isLoading && <Skeleton className="h-8" />}
          {convs.data?.length === 0 && <p className="px-2 py-3 text-[12.5px] text-muted-foreground">No conversations yet.</p>}
          {convs.data?.map((c) => (
            <div key={c.id} className={`group flex items-center rounded-md ${c.id === conversationId ? "bg-surface-2" : "hover:bg-surface-2/60"}`}>
              <button type="button" onClick={() => { router.replace(`/repositories/${repo.id}/chat?c=${c.id}`, { scroll: false }); }} className="min-w-0 flex-1 px-2 py-1.5 text-left">
                <div className="truncate text-[12.5px]">{c.title || "Untitled"}</div>
                <div className="text-[11px] text-muted-foreground">{timeAgo(c.updated_at)}</div>
              </button>
              <button type="button" aria-label={`Delete conversation ${c.title}`} onClick={() => void deleteConv(c.id)} className="mr-1 rounded p-1 text-muted-foreground opacity-0 hover:text-destructive focus:opacity-100 group-hover:opacity-100"><Trash2 className="size-3.5" /></button>
            </div>
          ))}
        </div>
      </aside>

      <section className="flex min-h-0 min-w-0 flex-col" aria-label="Chat">
        <div className="min-h-0 flex-1 overflow-y-auto" aria-live="polite">
          <div className="mx-auto max-w-3xl space-y-5 px-4 py-6">
            {messages.length === 0 ? (
              <div className="space-y-4 pt-8 text-center">
                <h2 className="text-lg font-semibold tracking-tight">Ask anything about {repo.name}</h2>
                <p className="mx-auto max-w-md text-[13px] text-muted-foreground">Answers are grounded in retrieved code and cite exact files and line ranges. Citations are checked against the index before they are shown.</p>
                <div className="mx-auto grid max-w-xl gap-2 sm:grid-cols-2">
                  {STARTERS.map((s) => <button key={s} type="button" onClick={() => void send(s)} className="rounded-lg border bg-surface p-3 text-left text-[13px] text-muted-foreground transition-colors hover:border-input hover:text-foreground">{s}</button>)}
                </div>
              </div>
            ) : messages.map((m) => <MessageView key={m.id} m={m} activeRef={active?.ref ?? null} onCitation={select} />)}
            {error && <Alert variant="error">{error}</Alert>}
            <div ref={bottomRef} />
          </div>
        </div>
        <form onSubmit={onSubmit} className="shrink-0 border-t bg-surface p-3">
          <div className="mx-auto flex max-w-3xl items-end gap-2">
            <Textarea value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={onKey} rows={1} maxLength={4000} aria-label="Your question" placeholder="Ask about the code… (Enter to send, Shift+Enter for newline)" className="max-h-40 min-h-9 resize-none" />
            {busy ? <Button type="button" variant="secondary" onClick={() => abortRef.current?.abort()} aria-label="Stop generating"><Square />Stop</Button>
              : <Button type="submit" disabled={!input.trim()} aria-label="Send message"><Send />Send</Button>}
            <Button type="button" variant="ghost" size="icon" className="hidden xl:inline-flex" onClick={() => setShowSource((s) => !s)} aria-label="Toggle source panel" aria-pressed={showSource}><PanelRightClose /></Button>
          </div>
        </form>
      </section>

      <aside className={`${showSource ? "hidden xl:block" : "hidden"} min-h-0 border-l bg-surface`} aria-label="Source viewer">
        <SourcePanel repoId={repo.id} citation={active} revealKey={revealKey} onClose={() => setActive(null)} />
      </aside>

      <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
        <DialogContent wide className="h-[80vh] p-0">
          <DialogTitle className="sr-only">Cited source</DialogTitle>
          <DialogDescription className="sr-only">The exact lines of code a citation refers to.</DialogDescription>
          <SourcePanel repoId={repo.id} citation={active} revealKey={revealKey} onClose={() => setDialogOpen(false)} />
        </DialogContent>
      </Dialog>
    </div>
  );
}

export default function ChatPage() {
  return <Suspense fallback={<Skeleton className="m-4 h-64" />}><ChatInner /></Suspense>;
}
