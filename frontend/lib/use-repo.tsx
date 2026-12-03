"use client";

import { createContext, useContext } from "react";
import useSWR from "swr";
import { api, ApiError } from "./api";
import type { IndexingJob, Repository } from "./types";

export function useRepository(id: string) {
  return useSWR<Repository, ApiError>(["repo", id], () => api.repos.get(id), {
    refreshInterval: (data) => (data && (data.status === "pending" || data.status === "indexing") ? 1500 : 0),
    shouldRetryOnError: false,
  });
}

export function useLatestJob(id: string, active: boolean) {
  return useSWR<IndexingJob, ApiError>(active ? ["job", id] : null, () => api.repos.latestJob(id), { refreshInterval: 1200 });
}

export const RepoContext = createContext<Repository | null>(null);
export function useRepoContext(): Repository {
  const r = useContext(RepoContext);
  if (!r) throw new Error("useRepoContext must be used inside a repository route");
  return r;
}
