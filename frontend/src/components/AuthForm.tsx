"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, setToken } from "@/lib/api";
import { useAuth } from "./AuthProvider";
import Logo from "./Logo";
import { ErrorBox } from "./ui";

/** Two-panel frame shared by log in, sign up, forgot password and reset password. */
export function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="grid min-h-screen lg:grid-cols-[1fr_1.1fr]">
      <div className="flex flex-col px-6 py-6 sm:px-12">
        <Logo />
        <div className="flex flex-1 items-center">
          <div className="mx-auto w-full max-w-sm py-12">{children}</div>
        </div>
      </div>

      <div className="relative hidden overflow-hidden bg-ink lg:flex lg:flex-col lg:justify-end lg:p-14">
        {/* Ruled-paper lines */}
        <div className="absolute inset-0 opacity-[0.07]" style={{ backgroundImage: "repeating-linear-gradient(transparent 0 39px, #fff 39px 40px)" }} />
        <div className="relative max-w-md">
          <p className="font-display text-5xl font-extrabold leading-[1.02] text-white">
            “Exam 1 is <span className="hl text-ink">October 8</span> and covers Chapters 1 through 5.”
          </p>
          <p className="mt-6 text-white/60">Upload each syllabus once and every date like this one ends up on your calendar.</p>
        </div>
      </div>
    </div>
  );
}

function GoogleG() {
  return (
    <svg viewBox="0 0 48 48" className="h-5 w-5" aria-hidden>
      <path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.4-.4-3.5z" />
      <path fill="#FF3D00" d="m6.3 14.7 6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z" />
      <path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-8l-6.5 5C9.5 39.6 16.2 44 24 44z" />
      <path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.4-.4-3.5z" />
    </svg>
  );
}

const GOOGLE_ERRORS: Record<string, string> = {
  access_denied: "Google sign-in was cancelled.",
  exchange_failed: "Google sign-in didn't go through. Try again.",
};

export default function AuthForm({ mode }: { mode: "login" | "signup" }) {
  const { login, signup, user, refresh } = useAuth();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [googleOn, setGoogleOn] = useState(false);

  useEffect(() => {
    if (user) router.replace("/dashboard");
  }, [user, router]);

  useEffect(() => {
    // Coming back from "Continue with Google": the token arrives in the #fragment.
    const hash = new URLSearchParams(window.location.hash.slice(1));
    const token = hash.get("token");
    if (token) {
      setToken(token);
      window.history.replaceState(null, "", "/login");
      refresh().then(() => router.replace("/dashboard"));
      return;
    }
    const q = new URLSearchParams(window.location.search);
    if (q.get("google") === "error") setError(GOOGLE_ERRORS[q.get("reason") ?? ""] ?? "Google sign-in didn't go through. Try again.");
    api<{ google: boolean }>("/api/auth/options")
      .then((o) => setGoogleOn(o.google))
      .catch(() => setGoogleOn(false));
  }, [refresh, router]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mode === "login") await login(email, password);
      else await signup(email, password, name);
      router.push(mode === "signup" ? "/upload?welcome=1" : "/dashboard");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function google() {
    setError(null);
    try {
      const { url } = await api<{ url: string }>("/api/auth/google");
      window.location.href = url;
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const login_ = mode === "login";

  return (
    <AuthLayout>
      <div>
        <h1 className="font-display text-5xl font-black leading-none">{login_ ? "Welcome back" : "Create your account"}</h1>
        <p className="mt-3 text-ink-soft">{login_ ? "Log in to see your deadlines." : "Free for students."}</p>
      </div>

      {googleOn && (
        <>
          <button type="button" onClick={google} className="btn-secondary mt-7 w-full py-3 text-base">
            <GoogleG /> Continue with Google
          </button>
          <div className="my-6 flex items-center gap-3 text-xs text-ink-faint">
            <span className="h-px flex-1 bg-rule" /> or with email <span className="h-px flex-1 bg-rule" />
          </div>
        </>
      )}

      <form onSubmit={submit} className={`space-y-5 ${googleOn ? "" : "mt-7"}`}>
        <ErrorBox message={error} />
        {!login_ && (
          <div>
            <label className="label" htmlFor="name">
              Name
            </label>
            <input id="name" className="input py-2.5" autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Alex Student" />
          </div>
        )}
        <div>
          <label className="label" htmlFor="email">
            Email
          </label>
          <input id="email" className="input py-2.5" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div>
          <div className="flex items-baseline justify-between">
            <label className="label" htmlFor="password">
              Password
            </label>
            {login_ && (
              <Link href="/forgot-password" className="text-[13px] font-semibold text-brand-600 hover:underline">
                Forgot password?
              </Link>
            )}
          </div>
          <input
            id="password"
            className="input py-2.5"
            type="password"
            autoComplete={login_ ? "current-password" : "new-password"}
            required
            minLength={6}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          {!login_ && <p className="mt-1.5 text-xs text-ink-soft">At least 6 characters.</p>}
        </div>
        <button className="btn-primary w-full py-3 text-base" disabled={busy}>
          {busy ? "One moment…" : login_ ? "Log in" : "Create account"}
        </button>
        <p className="text-center text-sm text-ink-soft">
          {login_ ? "No account yet? " : "Already have an account? "}
          <Link href={login_ ? "/signup" : "/login"} className="link">
            {login_ ? "Sign up" : "Log in"}
          </Link>
        </p>
      </form>
    </AuthLayout>
  );
}
