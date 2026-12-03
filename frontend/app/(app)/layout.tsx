"use client";

import { AppShell } from "@/components/app-shell";
import { AuthProvider, useAuth } from "@/lib/auth";
import { Skeleton } from "@/components/ui/misc";

function Gate({ children }: { children: React.ReactNode }) {
  const { user, isLoading } = useAuth();
  if (isLoading || !user)
    return (
      <div className="flex h-screen items-center justify-center" aria-busy="true" aria-label="Loading">
        <Skeleton className="h-8 w-40" />
      </div>
    );
  return <AppShell>{children}</AppShell>;
}

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <AuthProvider>
      <Gate>{children}</Gate>
    </AuthProvider>
  );
}
