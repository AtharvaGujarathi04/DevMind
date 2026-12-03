import Link from "next/link";
import { Logo } from "@/components/logo";

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center px-4 py-10">
      <Link href="/" aria-label="DevMind home" className="mb-8"><Logo className="text-lg" /></Link>
      <div className="w-full max-w-sm rounded-lg border bg-surface p-6">{children}</div>
      <p className="mt-6 text-[12px] text-muted-foreground">Understand. Investigate. Improve.</p>
    </main>
  );
}
