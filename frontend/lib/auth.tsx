"use client";

import { createContext, useCallback, useContext, useEffect, useRef, type ReactNode } from "react";
import useSWR from "swr";
import { useRouter } from "next/navigation";
import { api, ApiError } from "./api";
import type { User } from "./types";

interface AuthState { user: User | undefined; isLoading: boolean; logout: () => Promise<void>; refresh: () => Promise<unknown> }
const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const { data, isLoading, mutate, error } = useSWR<User, ApiError>("me", () => api.auth.me(), { shouldRetryOnError: false, revalidateOnFocus: false });
  const logout = useCallback(async () => {
    try { await api.auth.logout(); } finally {
      await mutate(undefined, { revalidate: false });
      router.replace("/login");
    }
  }, [mutate, router]);
  const clearing = useRef(false);
  useEffect(() => {
    if (error?.status === 401 && !clearing.current) {
      clearing.current = true;
      // clear the stale cookie first, otherwise the edge guard would bounce /login back to /dashboard
      api.auth.logout().catch(() => undefined).finally(() => router.replace("/login"));
    }
  }, [error, router]);
  return <Ctx.Provider value={{ user: data, isLoading, logout, refresh: mutate }}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth must be used within AuthProvider");
  return v;
}
