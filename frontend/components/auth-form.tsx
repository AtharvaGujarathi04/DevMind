"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import { api, ApiError } from "@/lib/api";
import { Alert } from "@/components/ui/misc";
import { Button } from "@/components/ui/button";
import { FieldError, Input, Label } from "@/components/ui/input";

export type AuthMode = "login" | "signup";
export interface AuthErrors { email?: string; password?: string; displayName?: string }

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function validateAuth(mode: AuthMode, v: { email: string; password: string; displayName: string }): AuthErrors {
  const errors: AuthErrors = {};
  if (!EMAIL_RE.test(v.email.trim())) errors.email = "Enter a valid email address.";
  if (mode === "signup") {
    if (!v.displayName.trim()) errors.displayName = "Enter your name.";
    if (v.password.length < 10) errors.password = "Use at least 10 characters.";
  } else if (!v.password) errors.password = "Enter your password.";
  return errors;
}

export function AuthForm({ mode }: { mode: AuthMode }) {
  const router = useRouter();
  const next = useSearchParams().get("next");
  const [values, setValues] = useState({ email: "", password: "", displayName: "" });
  const [errors, setErrors] = useState<AuthErrors>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const signup = mode === "signup";

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setServerError(null);
    const errs = validateAuth(mode, values);
    setErrors(errs);
    if (Object.keys(errs).length) return;
    setLoading(true);
    try {
      if (signup) await api.auth.register({ email: values.email.trim(), password: values.password, display_name: values.displayName.trim() });
      else await api.auth.login({ email: values.email.trim(), password: values.password });
      router.replace(next && next.startsWith("/") && !next.startsWith("//") ? next : "/dashboard");
    } catch (err) {
      setServerError(err instanceof ApiError ? err.message : "Something went wrong. Please try again.");
      setLoading(false);
    }
  }

  const set = (k: keyof typeof values) => (e: React.ChangeEvent<HTMLInputElement>) => setValues((v) => ({ ...v, [k]: e.target.value }));

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-4" aria-label={signup ? "Create account" : "Sign in"}>
      {serverError && <Alert variant="error">{serverError}</Alert>}
      {signup && (
        <div>
          <Label htmlFor="displayName">Name</Label>
          <Input id="displayName" autoComplete="name" value={values.displayName} onChange={set("displayName")} aria-invalid={!!errors.displayName} aria-describedby={errors.displayName ? "displayName-err" : undefined} />
          <FieldError id="displayName-err">{errors.displayName}</FieldError>
        </div>
      )}
      <div>
        <Label htmlFor="email">Email</Label>
        <Input id="email" type="email" autoComplete="email" value={values.email} onChange={set("email")} aria-invalid={!!errors.email} aria-describedby={errors.email ? "email-err" : undefined} />
        <FieldError id="email-err">{errors.email}</FieldError>
      </div>
      <div>
        <Label htmlFor="password">Password</Label>
        <Input id="password" type="password" autoComplete={signup ? "new-password" : "current-password"} value={values.password} onChange={set("password")} aria-invalid={!!errors.password} aria-describedby={errors.password ? "password-err" : undefined} />
        <FieldError id="password-err">{errors.password}</FieldError>
      </div>
      <Button type="submit" className="w-full" loading={loading}>{signup ? "Create account" : "Sign in"}</Button>
      <p className="text-center text-[13px] text-muted-foreground">
        {signup ? "Already have an account? " : "New to DevMind? "}
        <Link href={signup ? "/login" : "/signup"} className="text-primary hover:underline">{signup ? "Sign in" : "Create an account"}</Link>
      </p>
    </form>
  );
}
