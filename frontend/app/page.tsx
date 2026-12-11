import Link from "next/link";
import { ArrowRight, Bug, FileSearch, GitBranch, Layers, MessageSquare, ShieldCheck, Sparkles } from "lucide-react";
import { Logo } from "@/components/logo";
import { Button } from "@/components/ui/button";

const FEATURES = [
  { icon: Layers, title: "AST-aware indexing", body: "Python is parsed with the standard `ast` module; JavaScript, TypeScript and Java with tree-sitter. Chunks follow function and class boundaries, with exact line ranges." },
  { icon: FileSearch, title: "Hybrid retrieval", body: "Vector similarity, BM25-style keyword search and exact symbol/path matching are fused with reciprocal-rank fusion, then reranked with transparent signals." },
  { icon: MessageSquare, title: "Answers with checked citations", body: "Every [S#] reference is validated against the index. Invalid citations are stripped, and low-evidence questions get an honest “not enough evidence”." },
  { icon: Bug, title: "Evidence-backed issue investigation", body: "Paste a GitHub issue. Get affected files, labelled root-cause hypotheses, proposed diffs and suggested tests — each tied to retrieved code." },
  { icon: ShieldCheck, title: "Safe by construction", body: "Generated patches are proposals: never applied, never executed. Secrets are redacted before indexing and provider keys are encrypted and write-only." },
  { icon: GitBranch, title: "Bring your own model", body: "Works with any OpenAI-compatible endpoint. With no LLM configured it falls back to a clearly labelled extractive mode instead of inventing answers." },
];

const STEPS = [
  ["Connect", "Paste a public GitHub repository URL."],
  ["Index", "Files are filtered, redacted, parsed, chunked and embedded in the background."],
  ["Ask", "Chat with the codebase; click a citation to see the exact lines."],
  ["Investigate", "Turn an issue into a report with evidence, hypotheses and proposed fixes."],
];

const SCREENS = [
  { src: "/screens/explorer.png", alt: "DevMind code explorer with file tree, Monaco editor and symbol panel", label: "Explorer" },
  { src: "/screens/chat.png", alt: "DevMind chat answering a question about app.use with source citations and the cited code open", label: "Chat with validated citations" },
  { src: "/screens/investigation.png", alt: "DevMind investigation of Express issue 7350: progress steps, confidence and evidence tabs", label: "Issue investigation (evidence tab)" },
];

export default function Landing() {
  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-30 border-b bg-background/80 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-4">
          <Logo />
          <nav className="flex items-center gap-2" aria-label="Primary">
            <Button asChild variant="ghost" size="sm"><Link href="/login">Sign in</Link></Button>
            <Button asChild size="sm"><Link href="/signup">Get started</Link></Button>
          </nav>
        </div>
      </header>

      <main>
        <section className="relative overflow-hidden">
          <div className="pointer-events-none absolute inset-x-0 top-0 h-[28rem] bg-[radial-gradient(ellipse_at_top,hsl(var(--primary)/0.18),transparent_65%)]" aria-hidden />
          <div className="relative mx-auto max-w-4xl px-4 pb-16 pt-20 text-center sm:pt-28">
            <span className="mb-5 inline-flex items-center gap-1.5 rounded-full border bg-surface px-3 py-1 text-[12px] text-muted-foreground"><Sparkles className="size-3 text-primary" aria-hidden />Repository intelligence for developers</span>
            <h1 className="text-balance text-4xl font-semibold tracking-tight sm:text-6xl">Understand. Investigate. <span className="text-primary">Improve.</span></h1>
            <p className="mx-auto mt-5 max-w-2xl text-balance text-[15px] leading-relaxed text-muted-foreground sm:text-lg">
              Connect a public GitHub repository and ask questions grounded in its real code. DevMind cites the exact files and lines it used, and investigates issues with evidence instead of guesses.
            </p>
            <div className="mt-8 flex flex-wrap justify-center gap-3">
              <Button asChild size="lg"><Link href="/signup">Start free<ArrowRight /></Link></Button>
              <Button asChild size="lg" variant="secondary"><Link href="/login">Sign in</Link></Button>
            </div>
            <p className="mt-4 text-[12px] text-muted-foreground">Public repositories only · Open source · Self-hostable with Docker Compose</p>
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-4 pb-16" aria-labelledby="screens-h">
          <h2 id="screens-h" className="sr-only">Product screenshots</h2>
          <p className="mb-3 text-center text-[12px] text-muted-foreground">Real screenshots of a local run against live GitHub: the open-source Express.js repository (commit 43fca52) indexed with semantic embeddings (all-MiniLM-L6-v2), answers and the investigation of Express issue #7350 generated by the Groq-hosted openai/gpt-oss-20b. Reports are hypotheses; proposed patches are never applied or run.</p>
          <div className="grid grid-cols-[minmax(0,1fr)] gap-4 md:grid-cols-3">
            {SCREENS.map((s) => (
              <figure key={s.src} className="overflow-hidden rounded-lg border bg-surface">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={s.src} alt={s.alt} loading="lazy" className="aspect-[16/10] w-full object-cover object-top" />
                <figcaption className="border-t px-3 py-2 text-[12.5px] text-muted-foreground">{s.label}</figcaption>
              </figure>
            ))}
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-4 py-12" aria-labelledby="features-h">
          <h2 id="features-h" className="text-center text-2xl font-semibold tracking-tight">Built to be trusted</h2>
          <p className="mx-auto mt-2 max-w-xl text-center text-[14px] text-muted-foreground">Every claim is tied to retrieved code, and every limit is stated.</p>
          <div className="mt-10 grid grid-cols-[minmax(0,1fr)] gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {FEATURES.map(({ icon: Icon, title, body }) => (
              <div key={title} className="rounded-lg border bg-surface p-5">
                <span className="mb-3 flex size-9 items-center justify-center rounded-md bg-primary/10 text-primary"><Icon className="size-4" aria-hidden /></span>
                <h3 className="text-[14.5px] font-semibold">{title}</h3>
                <p className="mt-1.5 text-[13px] leading-relaxed text-muted-foreground">{body}</p>
              </div>
            ))}
          </div>
        </section>

        <section className="border-y bg-surface" aria-labelledby="how-h">
          <div className="mx-auto max-w-6xl px-4 py-14">
            <h2 id="how-h" className="text-center text-2xl font-semibold tracking-tight">How it works</h2>
            <ol className="mt-10 grid grid-cols-[minmax(0,1fr)] gap-6 sm:grid-cols-2 lg:grid-cols-4">
              {STEPS.map(([t, d], i) => (
                <li key={t} className="relative">
                  <span className="mb-2 flex size-7 items-center justify-center rounded-full border border-primary/40 bg-primary/10 text-[12px] font-semibold text-primary">{i + 1}</span>
                  <h3 className="text-[14px] font-semibold">{t}</h3>
                  <p className="mt-1 text-[13px] text-muted-foreground">{d}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-4 py-14" aria-labelledby="tech-h">
          <h2 id="tech-h" className="text-center text-2xl font-semibold tracking-tight">Under the hood</h2>
          <ul className="mx-auto mt-6 flex max-w-3xl flex-wrap justify-center gap-2 text-[12.5px]">
            {["FastAPI", "PostgreSQL + pgvector", "SQLAlchemy 2 + Alembic", "tree-sitter", "Python ast", "Next.js App Router", "TypeScript", "Tailwind CSS", "Monaco Editor", "Docker Compose"].map((t) => (
              <li key={t} className="rounded-md border bg-surface px-2.5 py-1 text-muted-foreground">{t}</li>
            ))}
          </ul>
        </section>

        <section className="mx-auto max-w-3xl px-4 pb-20 text-center">
          <h2 className="text-2xl font-semibold tracking-tight">Point it at a repository and ask.</h2>
          <div className="mt-6"><Button asChild size="lg"><Link href="/signup">Create an account<ArrowRight /></Link></Button></div>
        </section>
      </main>

      <footer className="border-t">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2 px-4 py-6 text-[12.5px] text-muted-foreground">
          <Logo className="text-foreground" /><span>DevMind MVP · Understand. Investigate. Improve.</span>
        </div>
      </footer>
    </div>
  );
}
