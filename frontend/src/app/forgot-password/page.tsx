"use client";

import Link from "next/link";
import { useState } from "react";
import { MailCheck } from "lucide-react";
import { AuthLayout } from "@/components/AuthForm";
import { ErrorBox } from "@/components/ui";
import { api } from "@/lib/api";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState<null | { email_enabled: boolean }>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setSent(await api<{ ok: boolean; email_enabled: boolean }>("/api/auth/forgot", { method: "POST", json: { email } }));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthLayout>
      {sent ? (
        <div>
          <MailCheck className="h-10 w-10 text-brand-600" strokeWidth={1.5} />
          <h1 className="mt-4 font-display text-5xl font-black leading-none">Check your email</h1>
          {sent.email_enabled ? (
            <p className="mt-3 text-ink-soft">
              If there&apos;s an account for <b className="text-ink">{email}</b>, a reset link is on its way. It works for 30 minutes. Check spam if
              it doesn&apos;t show up.
            </p>
          ) : (
            <p className="mt-3 text-ink-soft">
              This server can&apos;t send email yet, so no link was sent. Ask whoever runs the app to set <code>SMTP_USER</code> and{" "}
              <code>SMTP_PASSWORD</code>. Running it locally? Set <code>DEV_PRINT_EMAILS=1</code> and the link is printed in the backend console.
            </p>
          )}
          <Link href="/login" className="btn-secondary mt-8 w-full py-3">
            Back to log in
          </Link>
        </div>
      ) : (
        <form onSubmit={submit} className="space-y-5">
          <div>
            <h1 className="font-display text-5xl font-black leading-none">Reset your password</h1>
            <p className="mt-3 text-ink-soft">Enter your email and we&apos;ll send you a link to choose a new one.</p>
          </div>
          <ErrorBox message={error} />
          <div>
            <label className="label" htmlFor="email">
              Email
            </label>
            <input id="email" className="input py-2.5" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </div>
          <button className="btn-primary w-full py-3 text-base" disabled={busy}>
            {busy ? "Sending…" : "Send reset link"}
          </button>
          <p className="text-center text-sm text-ink-soft">
            Remembered it?{" "}
            <Link href="/login" className="link">
              Log in
            </Link>
          </p>
        </form>
      )}
    </AuthLayout>
  );
}
