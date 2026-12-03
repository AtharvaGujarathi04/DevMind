import { Suspense } from "react";
import { AuthForm } from "@/components/auth-form";

export const metadata = { title: "Create account" };

export default function SignupPage() {
  return (
    <>
      <h1 className="mb-1 text-lg font-semibold">Create your account</h1>
      <p className="mb-5 text-[13px] text-muted-foreground">Connect a GitHub repository and start asking questions.</p>
      <Suspense><AuthForm mode="signup" /></Suspense>
    </>
  );
}
