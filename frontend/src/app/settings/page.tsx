"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { CalendarCheck, Check, Copy, GraduationCap, RefreshCw, Rss } from "lucide-react";
import AppShell from "@/components/AppShell";
import { useAuth } from "@/components/AuthProvider";
import { ErrorBox, Notice, PageHeader } from "@/components/ui";
import { api, API_URL, type CalEvent, type Health } from "@/lib/api";

interface GStatus {
  configured: boolean;
  connected: boolean;
  email: string | null;
}
interface CalStatus {
  feed_url: string | null;
  webcal_url: string | null;
  canvas_connected: boolean;
}
interface CanvasResult {
  created: number;
  updated: number;
  courses_created: number;
  to_check: number;
}

function Section({ icon: Icon, title, sub, children }: { icon: typeof Rss; title: string; sub: string; children: React.ReactNode }) {
  return (
    <section className="card p-6">
      <div className="flex gap-4">
        <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg bg-paper text-ink">
          <Icon className="h-5 w-5" />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="text-lg font-bold">{title}</h2>
          <p className="muted mt-0.5">{sub}</p>
          <div className="mt-5">{children}</div>
        </div>
      </div>
    </section>
  );
}

export default function CalendarSyncPage() {
  const { refresh } = useAuth();
  const [status, setStatus] = useState<GStatus | null>(null);
  const [cal, setCal] = useState<CalStatus | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [events, setEvents] = useState<CalEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [toCheck, setToCheck] = useState(0);
  const [busy, setBusy] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [canvasUrl, setCanvasUrl] = useState("");

  async function load() {
    try {
      const [s, e, c, h] = await Promise.all([
        api<GStatus>("/api/google/status"),
        api<CalEvent[]>("/api/events?confirmed=true"),
        api<CalStatus>("/api/calendars"),
        api<Health>("/api/health"),
      ]);
      setStatus(s);
      setEvents(e);
      setCal(c);
      setHealth(h);
    } catch (err) {
      setError((err as Error).message);
    }
  }

  useEffect(() => {
    load();
    const p = new URLSearchParams(window.location.search);
    if (p.get("google") === "connected") {
      setNotice("Google Calendar connected. You can sync your deadlines now.");
      refresh();
    } else if (p.get("google") === "error") setError(`Google sign-in failed (${p.get("reason")}). Please try again.`);
    if (p.get("google")) window.history.replaceState(null, "", "/settings");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function run<T>(key: string, fn: () => Promise<T>) {
    setBusy(key);
    setError(null);
    setNotice(null);
    try {
      return await fn();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  const connect = () =>
    run("connect", async () => {
      const { url } = await api<{ url: string }>("/api/google/auth-url");
      window.location.href = url;
    });

  const disconnect = () =>
    run("disconnect", async () => {
      await api("/api/google/disconnect", { method: "POST" });
      setNotice("Disconnected from Google Calendar.");
      load();
      refresh();
    });

  const sync = (all: boolean) =>
    run("sync", async () => {
      const r = await api<{ created: number; updated: number; failed: number; errors: string[] }>("/api/google/sync", {
        method: "POST",
        json: { event_ids: all ? events.map((e) => e.id) : null },
      });
      setNotice(`Synced: ${r.created} added, ${r.updated} updated${r.failed ? `, ${r.failed} failed` : ""}.`);
      if (r.errors.length) setError(r.errors.join("\n"));
      load();
    });

  async function copyFeed() {
    if (!cal?.feed_url) return;
    try {
      await navigator.clipboard.writeText(cal.feed_url);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setError("Couldn't copy. Select the link and copy it by hand.");
    }
  }

  const resetFeed = () =>
    run("reset", async () => {
      if (!window.confirm("Make a new link? Calendars subscribed to the old link stop updating, and you'll need to subscribe again.")) return;
      const r = await api<CalStatus>("/api/calendars/feed/reset", { method: "POST" });
      setCal((c) => (c ? { ...c, ...r } : c));
      setNotice("New calendar link made. The old one no longer works.");
    });

  const connectCanvas = (e: React.FormEvent) => {
    e.preventDefault();
    run("canvas", async () => {
      const r = await api<CanvasResult>("/api/calendars/canvas", { method: "POST", json: { feed_url: canvasUrl } });
      setCanvasUrl("");
      setToCheck(r.to_check);
      setNotice(`Canvas connected: ${r.created} deadlines imported${r.courses_created ? `, ${r.courses_created} new courses added` : ""}.`);
      load();
    });
  };

  const syncCanvas = () =>
    run("canvas", async () => {
      const r = await api<CanvasResult>("/api/calendars/canvas/sync", { method: "POST" });
      setToCheck(r.to_check);
      setNotice(`Canvas updated: ${r.created} new, ${r.updated} checked.`);
      load();
    });

  const disconnectCanvas = () =>
    run("canvas", async () => {
      await api("/api/calendars/canvas", { method: "DELETE" });
      setNotice("Canvas disconnected. Deadlines already imported were kept.");
      load();
    });

  const synced = events.filter((e) => e.google_event_id).length;

  return (
    <AppShell>
      <PageHeader title="Calendar sync" sub="Send your confirmed deadlines to the calendar you already use, and pull assignments in from Canvas." />
      <div className="max-w-3xl space-y-4">
        <ErrorBox message={error} />
        {notice && <Notice>{notice}</Notice>}

        {/* ---------- Google ---------- */}
        <Section icon={CalendarCheck} title="Google Calendar" sub="Adds each deadline to your Google Calendar with a reminder the day before.">
          {!status ? (
            <div className="h-10 animate-pulse rounded-lg bg-rule-soft" />
          ) : !status.configured ? (
            <div className="space-y-3 text-sm">
              <p className="font-semibold">Google sign-in isn&apos;t set up on the server yet. One-time setup:</p>
              <ol className="list-decimal space-y-1.5 pl-5 text-ink-soft marker:font-bold marker:text-ink">
                <li>
                  In <b className="text-ink">console.cloud.google.com</b>, open your project, turn on the <b className="text-ink">Google Calendar API</b>.
                </li>
                <li>
                  Under <b className="text-ink">Credentials</b>, open your OAuth client and add this redirect URI:{" "}
                  <code className="break-all rounded bg-rule-soft px-1 text-ink">{API_URL}/api/google/callback</code>
                </li>
                <li>
                  On the backend host (Render), set <code className="rounded bg-rule-soft px-1 text-ink">GOOGLE_CLIENT_ID</code>,{" "}
                  <code className="rounded bg-rule-soft px-1 text-ink">GOOGLE_CLIENT_SECRET</code> and{" "}
                  <code className="rounded bg-rule-soft px-1 text-ink">GOOGLE_REDIRECT_URI</code> (the same URI as above).
                </li>
                <li>
                  Under <b className="text-ink">OAuth consent screen</b>, add each tester&apos;s Gmail as a test user.
                </li>
              </ol>
            </div>
          ) : (
            <>
              {health && health.google_redirect_ok === false && (
                <div className="mb-4 rounded-lg border border-hi-deep/40 bg-hi-soft px-4 py-3 text-sm text-[#5C4A00]">
                  The server&apos;s <code>GOOGLE_REDIRECT_URI</code> still points at localhost. Set it to{" "}
                  <code className="break-all">{API_URL}/api/google/callback</code> or connecting will fail.
                </div>
              )}
              {status.connected ? (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex items-center gap-2 text-sm">
                      <span className="h-2 w-2 rounded-full bg-[#1F8A5B]" />
                      <b>Connected</b>
                      <span className="text-ink-soft">{status.email ?? "Google account"}</span>
                    </div>
                    <button className="btn-ghost py-1.5" onClick={disconnect} disabled={busy !== null}>
                      Disconnect
                    </button>
                  </div>
                  <div className="mt-4 grid grid-cols-3 divide-x divide-rule rounded-lg border border-rule">
                    {[
                      ["Confirmed", events.length],
                      ["On Google", synced],
                      ["Not synced yet", events.length - synced],
                    ].map(([label, n]) => (
                      <div key={label} className="px-4 py-3">
                        <div className="tabular font-display text-3xl font-extrabold leading-none">{n}</div>
                        <div className="mt-1 text-xs text-ink-soft">{label}</div>
                      </div>
                    ))}
                  </div>
                  <div className="mt-4 flex flex-wrap gap-2">
                    <button className="btn-primary" disabled={busy !== null || events.length - synced === 0} onClick={() => sync(false)}>
                      {busy === "sync" ? "Syncing…" : `Sync ${events.length - synced} new deadlines`}
                    </button>
                    <button className="btn-secondary" disabled={busy !== null || events.length === 0} onClick={() => sync(true)}>
                      <RefreshCw className="h-4 w-4" /> Sync everything again
                    </button>
                  </div>
                </>
              ) : (
                <button className="btn-primary" onClick={connect} disabled={busy !== null}>
                  Connect Google Calendar
                </button>
              )}
            </>
          )}
        </Section>

        {/* ---------- Apple / Outlook / anything ---------- */}
        <Section
          icon={Rss}
          title="Apple Calendar, Outlook and others"
          sub="Subscribe once and your deadlines stay up to date on their own. Works with iPhone, Mac, Outlook and Google too."
        >
          {!cal?.feed_url ? (
            <div className="h-10 animate-pulse rounded-lg bg-rule-soft" />
          ) : (
            <>
              <div className="flex gap-2">
                <input className="input font-mono text-xs" readOnly value={cal.feed_url} onFocus={(e) => e.target.select()} aria-label="Your calendar link" />
                <button className="btn-secondary shrink-0" onClick={copyFeed}>
                  {copied ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />} {copied ? "Copied" : "Copy"}
                </button>
              </div>
              <div className="mt-3 flex flex-wrap gap-2">
                <a href={cal.webcal_url ?? "#"} className="btn-primary">
                  Open in Apple Calendar
                </a>
                <button className="btn-ghost" onClick={resetFeed} disabled={busy !== null}>
                  Make a new link
                </button>
              </div>
              <details className="mt-4 text-sm text-ink-soft">
                <summary className="cursor-pointer font-semibold text-ink">How to add it by hand</summary>
                <ul className="mt-2 list-disc space-y-1.5 pl-5">
                  <li>
                    <b className="text-ink">iPhone:</b> Settings, Calendar, Accounts, Add Account, Other, Add Subscribed Calendar, then paste the link.
                  </li>
                  <li>
                    <b className="text-ink">Mac:</b> Calendar app, File, New Calendar Subscription, then paste the link.
                  </li>
                  <li>
                    <b className="text-ink">Outlook:</b> Add calendar, Subscribe from web, then paste the link.
                  </li>
                </ul>
                <p className="mt-2">
                  Calendar apps check for changes every few hours. Keep this link private: anyone with it can see your deadlines.
                </p>
              </details>
            </>
          )}
        </Section>

        {/* ---------- Canvas ---------- */}
        <Section icon={GraduationCap} title="Canvas" sub="Import assignments, quizzes and exams from Canvas. Courses are matched by course code, and new ones are added. When Canvas and your syllabus disagree, you choose which is right.">
          {toCheck > 0 && (
            <Link href="/changes" className="mb-3 block rounded-lg border border-hi-deep/40 bg-hi-soft px-3 py-2 text-sm font-semibold text-[#5C4A00]">
              Canvas and your syllabus disagree on {toCheck} thing{toCheck === 1 ? "" : "s"}. Check them
            </Link>
          )}
          {cal?.canvas_connected ? (
            <div className="flex flex-wrap items-center gap-2">
              <span className="mr-auto flex items-center gap-2 text-sm">
                <span className="h-2 w-2 rounded-full bg-[#1F8A5B]" /> <b>Connected</b>
              </span>
              <button className="btn-primary" onClick={syncCanvas} disabled={busy !== null}>
                <RefreshCw className="h-4 w-4" /> {busy === "canvas" ? "Importing…" : "Import new assignments"}
              </button>
              <button className="btn-ghost" onClick={disconnectCanvas} disabled={busy !== null}>
                Disconnect
              </button>
            </div>
          ) : (
            <form onSubmit={connectCanvas}>
              <label className="label" htmlFor="canvas">
                Your Canvas calendar feed link
              </label>
              <div className="flex gap-2">
                <input
                  id="canvas"
                  className="input"
                  required
                  placeholder="https://yourschool.instructure.com/feeds/calendars/user_….ics"
                  value={canvasUrl}
                  onChange={(e) => setCanvasUrl(e.target.value)}
                />
                <button className="btn-primary shrink-0" disabled={busy !== null || !canvasUrl.trim()}>
                  {busy === "canvas" ? "Importing…" : "Import"}
                </button>
              </div>
              <p className="mt-2 text-xs text-ink-soft">
                In Canvas, open <b className="text-ink">Calendar</b>, click <b className="text-ink">Calendar Feed</b> at the bottom right, and copy the link.
              </p>
            </form>
          )}
        </Section>
      </div>
    </AppShell>
  );
}
