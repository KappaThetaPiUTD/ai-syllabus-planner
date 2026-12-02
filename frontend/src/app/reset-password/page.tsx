"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { AuthLayout } from "@/components/AuthForm";
import { useAuth } from "@/components/AuthProvider";
import { ErrorBox } from "@/components/ui";
import { api, setToken } from "@/lib/api";

export default function ResetPasswordPage() {
  const router = useRouter();
  const { refresh } = useAuth();
  const [token, setTok] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setTok(new URLSearchParams(window.location.search).get("token"));
  }, []);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (password !== confirm) {
      setError("The two passwords don't match.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ access_token: string }>("/api/auth/reset", { method: "POST", json: { token, password } });
      setToken(r.access_token);
      await refresh();
      router.replace("/dashboard");
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <AuthLayout>
      <form onSubmit={submit} className="space-y-5">
        <div>
          <h1 className="font-display text-5xl font-black leading-none">Choose a new password</h1>
          <p className="mt-3 text-ink-soft">You&apos;ll be logged in right after.</p>
        </div>
        {token === null ? null : !token ? (
          <ErrorBox message="This page needs the link from your reset email. Ask for a new link below." />
        ) : (
          <ErrorBox message={error} />
        )}
        <div>
          <label className="label" htmlFor="pw">
            New password
          </label>
          <input id="pw" className="input py-2.5" type="password" autoComplete="new-password" minLength={6} required value={password} onChange={(e) => setPassword(e.target.value)} />
          <p className="mt-1.5 text-xs text-ink-soft">At least 6 characters.</p>
        </div>
        <div>
          <label className="label" htmlFor="pw2">
            Type it again
          </label>
          <input id="pw2" className="input py-2.5" type="password" autoComplete="new-password" minLength={6} required value={confirm} onChange={(e) => setConfirm(e.target.value)} />
        </div>
        <button className="btn-primary w-full py-3 text-base" disabled={busy || !token}>
          {busy ? "Saving…" : "Save password"}
        </button>
        <p className="text-center text-sm text-ink-soft">
          Link expired?{" "}
          <Link href="/forgot-password" className="link">
            Get a new one
          </Link>
        </p>
      </form>
    </AuthLayout>
  );
}
