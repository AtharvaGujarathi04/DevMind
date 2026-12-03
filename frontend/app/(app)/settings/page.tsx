"use client";

import { useEffect, useState, type FormEvent } from "react";
import useSWR from "swr";
import { CheckCircle2, KeyRound, Trash2 } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { validateAuth } from "@/components/auth-form";
import { Alert, Skeleton } from "@/components/ui/misc";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { FieldError, Input, Label } from "@/components/ui/input";

const selectCls = "h-9 w-full rounded-md border bg-surface-2 px-3 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

function ProfileCard() {
  const { user, refresh } = useAuth();
  const [name, setName] = useState(user?.display_name ?? "");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [loading, setLoading] = useState(false);
  useEffect(() => setName(user?.display_name ?? ""), [user?.display_name]);
  async function save(e: FormEvent) {
    e.preventDefault();
    setMsg(null);
    if (name.trim().length < 1) { setMsg({ ok: false, text: "Display name is required." }); return; }
    setLoading(true);
    try { await api.auth.updateProfile(name.trim()); await refresh(); setMsg({ ok: true, text: "Profile updated." }); }
    catch (err) { setMsg({ ok: false, text: err instanceof ApiError ? err.message : "Update failed." }); }
    finally { setLoading(false); }
  }
  return (
    <Card>
      <CardHeader><CardTitle>Profile</CardTitle></CardHeader>
      <CardContent>
        <form onSubmit={save} className="max-w-md space-y-3">
          <div className="space-y-1.5"><Label htmlFor="email">Email</Label><Input id="email" value={user?.email ?? ""} disabled readOnly /></div>
          <div className="space-y-1.5"><Label htmlFor="display_name">Display name</Label><Input id="display_name" value={name} onChange={(e) => setName(e.target.value)} maxLength={80} /></div>
          {msg && <Alert variant={msg.ok ? "success" : "error"}>{msg.text}</Alert>}
          <Button type="submit" loading={loading}>Save</Button>
        </form>
      </CardContent>
    </Card>
  );
}

function PasswordCard() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [ok, setOk] = useState(false);
  const [loading, setLoading] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setErr(null); setOk(false);
    if (!current) { setErr("Enter your current password."); return; }
    const v = validateAuth("signup", { email: "x@example.com", password: next, displayName: "x" }).password;
    if (v) { setErr(`New password: ${v}`); return; }
    setLoading(true);
    try { await api.auth.changePassword({ current_password: current, new_password: next }); setOk(true); setCurrent(""); setNext(""); }
    catch (e2) { setErr(e2 instanceof ApiError ? e2.message : "Could not change password."); }
    finally { setLoading(false); }
  }
  return (
    <Card>
      <CardHeader><CardTitle>Change password</CardTitle></CardHeader>
      <CardContent>
        <form onSubmit={submit} className="max-w-md space-y-3">
          <div className="space-y-1.5"><Label htmlFor="cur">Current password</Label><Input id="cur" type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} /></div>
          <div className="space-y-1.5"><Label htmlFor="new">New password</Label><Input id="new" type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} /></div>
          {err && <FieldError>{err}</FieldError>}
          {ok && <Alert variant="success">Password changed.</Alert>}
          <Button type="submit" loading={loading}>Update password</Button>
        </form>
      </CardContent>
    </Card>
  );
}

function LLMCard() {
  const { data, error, isLoading, mutate } = useSWR("llm-settings", () => api.account.llm());
  const [provider, setProvider] = useState<string>("");
  const [model, setModel] = useState("");
  const [key, setKey] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => { if (data) { setProvider(data.user_provider ?? ""); setModel(data.user_model ?? ""); } }, [data]);

  if (isLoading) return <Skeleton className="h-64" />;
  if (error || !data) return <Alert variant="error">{error?.message ?? "Could not load settings"}</Alert>;

  const providers = Object.entries(data.supported_providers);
  const saved = data.saved_keys.find((k) => k.provider === provider);

  async function save(e: FormEvent) {
    e.preventDefault();
    setMsg(null); setLoading(true);
    try {
      await api.account.updateLlm({ provider: provider || null, model: model.trim() || null, ...(key.trim() ? { api_key: key.trim() } : {}) });
      setKey(""); await mutate();
      setMsg({ ok: true, text: "LLM settings saved." });
    } catch (err) { setMsg({ ok: false, text: err instanceof ApiError ? err.message : "Save failed." }); }
    finally { setLoading(false); }
  }
  async function removeKey(p: string) {
    setMsg(null);
    try { await api.account.deleteKey(p); await mutate(); setMsg({ ok: true, text: `Removed the saved ${p} key.` }); }
    catch (err) { setMsg({ ok: false, text: err instanceof ApiError ? err.message : "Could not remove key." }); }
  }

  return (
    <Card>
      <CardHeader><CardTitle>LLM provider</CardTitle>
        <Badge variant={data.active.configured ? "success" : "warning"}>{data.active.configured ? `Active: ${data.active.provider}${data.active.model ? ` · ${data.active.model}` : ""}` : "No LLM configured (extractive mode)"}</Badge>
      </CardHeader>
      <CardContent className="space-y-4">
        {!data.active.configured && <Alert variant="info" title="Running without an LLM">Chat and investigations still work, but answers are assembled directly from retrieved code and clearly labelled “extractive”. Add a key below for generated answers.</Alert>}
        <form onSubmit={save} className="max-w-md space-y-3">
          <div className="space-y-1.5">
            <Label htmlFor="provider">Provider</Label>
            <select id="provider" className={selectCls} value={provider} onChange={(e) => { setProvider(e.target.value); setModel(""); }}>
              <option value="">Server default{data.server_default.configured ? ` (${data.server_default.provider})` : " (none)"}</option>
              {providers.map(([p]) => <option key={p} value={p}>{p}</option>)}
            </select>
          </div>
          {provider && (
            <>
              <div className="space-y-1.5"><Label htmlFor="model">Model</Label><Input id="model" value={model} onChange={(e) => setModel(e.target.value)} placeholder={data.supported_providers[provider]?.default_model} /></div>
              <div className="space-y-1.5">
                <Label htmlFor="api_key">API key</Label>
                <Input id="api_key" type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} placeholder={saved ? `Saved (…${saved.last4}) — leave blank to keep` : "Paste your API key"} />
                <p className="text-[11.5px] text-muted-foreground">Encrypted at rest and never sent back to the browser. Only the last 4 characters are shown.</p>
              </div>
            </>
          )}
          {msg && <Alert variant={msg.ok ? "success" : "error"}>{msg.text}</Alert>}
          <Button type="submit" loading={loading}>Save</Button>
        </form>
        {data.saved_keys.length > 0 && (
          <div>
            <div className="mb-1.5 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Saved keys</div>
            <ul className="space-y-1">
              {data.saved_keys.map((k) => (
                <li key={k.provider} className="flex items-center gap-2 rounded-md border px-3 py-1.5 text-[13px]"><KeyRound className="size-3.5 text-muted-foreground" aria-hidden /><span className="font-medium">{k.provider}</span><span className="font-mono text-muted-foreground">…{k.last4}</span>
                  <Button variant="ghost" size="icon" className="ml-auto" aria-label={`Remove ${k.provider} key`} onClick={() => void removeKey(k.provider)}><Trash2 /></Button></li>
              ))}
            </ul>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function EmbeddingCard() {
  const { data } = useSWR("llm-settings", () => api.account.llm());
  if (!data) return null;
  const e = data.embedding;
  return (
    <Card>
      <CardHeader><CardTitle>Embeddings &amp; indexing</CardTitle></CardHeader>
      <CardContent className="space-y-3 text-[13px]">
        <dl className="grid max-w-md grid-cols-2 gap-y-1.5">
          <dt className="text-muted-foreground">Provider</dt><dd className="text-right">{e.provider}</dd>
          <dt className="text-muted-foreground">Model</dt><dd className="text-right font-mono text-[12px]">{e.model}</dd>
          <dt className="text-muted-foreground">Dimensions</dt><dd className="text-right tabular-nums">{e.dimensions}</dd>
          <dt className="text-muted-foreground">Semantic</dt><dd className="text-right">{e.semantic ? <span className="inline-flex items-center gap-1 text-success"><CheckCircle2 className="size-3.5" />yes</span> : "no (hash-based, dev only)"}</dd>
        </dl>
        {!e.semantic && <Alert variant="warning" title="Development embeddings">The local hash embedder gives lexical, not semantic, similarity. Configure an OpenAI-compatible or sentence-transformers embedding provider on the server for real semantic search. Embeddings are configured server-side, not per user.</Alert>}
      </CardContent>
    </Card>
  );
}

export default function SettingsPage() {
  return (
    <div className="mx-auto max-w-3xl space-y-5 p-6">
      <div><h1 className="text-xl font-semibold tracking-tight">Settings</h1><p className="text-[13px] text-muted-foreground">Account, LLM provider and indexing configuration.</p></div>
      <ProfileCard />
      <LLMCard />
      <EmbeddingCard />
      <PasswordCard />
    </div>
  );
}
