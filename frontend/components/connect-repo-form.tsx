"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { GitBranch } from "lucide-react";
import { mutate } from "swr";
import { api, ApiError } from "@/lib/api";
import { Alert } from "@/components/ui/misc";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

const GITHUB_RE = /^(https:\/\/(www\.)?github\.com\/|github\.com\/)?[A-Za-z0-9-]+\/[A-Za-z0-9._-]+(\.git)?\/?$/;

export function ConnectRepoForm({ compact = false }: { compact?: boolean }) {
  const router = useRouter();
  const [url, setUrl] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setNotice(null);
    const value = url.trim();
    if (!GITHUB_RE.test(value.replace(/\/(tree|blob|issues|pull)\/.*$/, ""))) {
      setError("Enter a public GitHub repository URL, e.g. https://github.com/expressjs/express");
      return;
    }
    setLoading(true);
    try {
      const res = await api.repos.connect(value);
      await Promise.all([mutate("repos"), mutate("dashboard")]);
      setUrl("");
      if (res.already_connected) setNotice("This repository is already connected.");
      router.push(`/repositories/${res.repository.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not connect the repository.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-2" aria-label="Connect repository">
      <div className="flex gap-2">
        <div className="relative flex-1">
          <GitBranch className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
          <Input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://github.com/expressjs/express" aria-label="GitHub repository URL" className="pl-9" aria-invalid={!!error} />
        </div>
        <Button type="submit" loading={loading} size={compact ? "sm" : "default"}>Connect</Button>
      </div>
      {error && <Alert variant="error">{error}</Alert>}
      {notice && <Alert variant="info">{notice}</Alert>}
    </form>
  );
}
