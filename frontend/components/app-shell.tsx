"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import useSWR from "swr";
import { ChevronsUpDown, FolderGit2, LayoutDashboard, LogOut, Menu, Plus, Settings, X } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/utils";
import { Logo } from "@/components/logo";
import { RepoStatusBadge } from "@/components/status";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown";
import { Skeleton } from "@/components/ui/misc";

const NAV = [
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { href: "/repositories", label: "Repositories", icon: FolderGit2 },
  { href: "/settings", label: "Settings", icon: Settings },
];

function RepoSwitcher() {
  const router = useRouter();
  const pathname = usePathname();
  const { data: repos } = useSWR("repos", () => api.repos.list());
  const currentId = pathname.match(/^\/repositories\/([0-9a-f-]{36})/)?.[1];
  const current = repos?.find((r) => r.id === currentId);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="secondary" size="sm" className="max-w-[16rem] justify-between gap-2" aria-label="Select repository">
          <FolderGit2 className="text-muted-foreground" />
          <span className="truncate">{current ? current.full_name : "Select repository"}</span>
          <ChevronsUpDown className="text-muted-foreground" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-72">
        <DropdownMenuLabel>Repositories</DropdownMenuLabel>
        {!repos && <Skeleton className="m-2 h-6" />}
        {repos?.length === 0 && <p className="px-2 py-2 text-[13px] text-muted-foreground">No repositories yet.</p>}
        {repos?.map((r) => (
          <DropdownMenuItem key={r.id} onSelect={() => router.push(`/repositories/${r.id}`)} className="justify-between">
            <span className="truncate">{r.full_name}</span>
            <RepoStatusBadge status={r.status} truncated={r.is_truncated} />
          </DropdownMenuItem>
        ))}
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => router.push("/repositories?connect=1")}><Plus className="size-4" />Connect repository</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function SidebarNav({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  return (
    <nav aria-label="Main" className="flex flex-col gap-0.5 px-2">
      {NAV.map(({ href, label, icon: Icon }) => {
        const active = pathname === href || (href !== "/dashboard" && pathname.startsWith(href));
        return (
          <Link key={href} href={href} onClick={onNavigate} aria-current={active ? "page" : undefined}
            className={cn("flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-[13px] font-medium transition-colors", active ? "bg-surface-2 text-foreground" : "text-muted-foreground hover:bg-surface-2/60 hover:text-foreground")}>
            <Icon className="size-4" aria-hidden />{label}
          </Link>
        );
      })}
    </nav>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const { user, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const { data: repos } = useSWR("repos", () => api.repos.list());
  const router = useRouter();
  return (
    <div className="flex h-screen overflow-hidden">
      <a href="#main" className="sr-only z-50 rounded bg-primary px-3 py-2 text-primary-foreground focus:not-sr-only focus:absolute focus:left-2 focus:top-2">Skip to content</a>
      <aside className="hidden w-56 shrink-0 flex-col border-r bg-surface md:flex">
        <div className="flex h-12 items-center px-4"><Link href="/dashboard" aria-label="DevMind"><Logo /></Link></div>
        <SidebarNav />
        <div className="mt-5 px-4 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Recent repositories</div>
        <div className="mt-1 flex-1 space-y-0.5 overflow-y-auto px-2">
          {repos?.slice(0, 8).map((r) => (
            <Link key={r.id} href={`/repositories/${r.id}`} className="block truncate rounded-md px-2.5 py-1.5 text-[13px] text-muted-foreground hover:bg-surface-2/60 hover:text-foreground">{r.full_name}</Link>
          ))}
        </div>
        <div className="border-t p-2 text-[11.5px] text-muted-foreground"><span className="px-2">v0.1.0 · MVP</span></div>
      </aside>

      {open && (
        <div className="fixed inset-0 z-40 md:hidden" role="dialog" aria-modal="true" aria-label="Navigation">
          <div className="absolute inset-0 bg-black/60" onClick={() => setOpen(false)} />
          <aside className="absolute inset-y-0 left-0 flex w-64 flex-col border-r bg-surface">
            <div className="flex h-12 items-center justify-between px-4"><Logo /><Button variant="ghost" size="icon" onClick={() => setOpen(false)} aria-label="Close menu"><X /></Button></div>
            <SidebarNav onNavigate={() => setOpen(false)} />
          </aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-12 shrink-0 items-center gap-2 border-b bg-surface px-3">
          <Button variant="ghost" size="icon" className="md:hidden" onClick={() => setOpen(true)} aria-label="Open menu"><Menu /></Button>
          <RepoSwitcher />
          <div className="ml-auto">
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="ghost" size="sm" aria-label="Account menu" className="gap-2">
                  <span className="flex size-6 items-center justify-center rounded-full bg-primary/20 text-[11px] font-semibold text-primary">{user?.display_name?.[0]?.toUpperCase() ?? "?"}</span>
                  <span className="hidden max-w-[10rem] truncate sm:inline">{user?.display_name}</span>
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuLabel>{user?.email}</DropdownMenuLabel>
                <DropdownMenuItem onSelect={() => router.push("/settings")}><Settings className="size-4" />Settings</DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuItem onSelect={() => void logout()}><LogOut className="size-4" />Sign out</DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </header>
        <main id="main" tabIndex={-1} className="min-h-0 flex-1 overflow-y-auto focus:outline-none">{children}</main>
      </div>
    </div>
  );
}
