import { Suspense } from "react";
import { AuthForm } from "@/components/auth-form";

export const metadata = { title: "Sign in" };

export default function LoginPage() {
  return (
    <>
      <h1 className="mb-1 text-lg font-semibold">Sign in</h1>
      <p className="mb-5 text-[13px] text-muted-foreground">Welcome back. Continue to your repositories.</p>
      <Suspense><AuthForm mode="login" /></Suspense>
    </>
  );
}
