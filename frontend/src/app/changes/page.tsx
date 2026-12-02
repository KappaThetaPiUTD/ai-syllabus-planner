"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { GraduationCap, Mail, Quote } from "lucide-react";
import AppShell from "@/components/AppShell";
import { ErrorBox, PageHeader } from "@/components/ui";
import { api, providerName, toISODate, type Course, type DetectResult, type ProposedChange } from "@/lib/api";

function ChangeCard({ c, courses, onDone }: { c: ProposedChange; courses: Course[]; onDone: (c: ProposedChange) => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [course, setCourse] = useState<number | "">(c.course_id ?? "");
  const [error, setError] = useState<string | null>(null);
  const needsCourse = c.kind === "new_item" && c.course_id === null;

  async function pick(option: string) {
    setBusy(option);
    setError(null);
    try {
      onDone(await api<ProposedChange>(`/api/changes/${c.id}`, { method: "POST", json: { option, course_id: course || null } }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  const Icon = c.source === "canvas" ? GraduationCap : Mail;
  return (
    <li className="card">
      <div className="flex items-start gap-3">
        <Icon className="mt-0.5 h-5 w-5 shrink-0 text-ink-soft" aria-hidden />
        <div className="min-w-0 flex-1">
          <p className="text-xs font-semibold text-ink-soft">
            {c.course_code ? `${c.course_code}, ` : ""}
            {c.source === "canvas" ? "Canvas vs your syllabus" : "From an announcement"}
          </p>
          <p className="mt-1 font-semibold">{c.message}</p>
          {c.evidence && (
            <blockquote className="mt-2 flex gap-2 border-l-2 border-rule pl-3 text-sm text-ink-soft">
              <Quote className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
              <span>{c.evidence}</span>
            </blockquote>
          )}
          {c.source === "message" && c.confidence < 0.9 && (
            <p className="mt-2 text-xs text-[#7A6300]">The message only gives a weekday, so double-check the date.</p>
          )}
          {needsCourse && (
            <select className="input mt-3 h-9 max-w-xs py-1 text-sm" value={course} onChange={(e) => setCourse(e.target.value ? Number(e.target.value) : "")} aria-label="Course">
              <option value="">Which course?</option>
              {courses.map((k) => (
                <option key={k.id} value={k.id}>
                  {k.code}
                </option>
              ))}
            </select>
          )}
          <div className="mt-3 flex flex-wrap gap-2">
            {c.options.map((o, i) => (
              <button
                key={o.key}
                className={i === 0 ? "btn-primary px-3 py-1.5 text-sm" : "btn-secondary px-3 py-1.5 text-sm"}
                onClick={() => pick(o.key)}
                disabled={busy !== null || (needsCourse && i === 0 && !course)}
              >
                {busy === o.key ? "Saving…" : o.label}
              </button>
            ))}
          </div>
          {error && <p className="mt-2 text-sm text-redpen">{error}</p>}
        </div>
      </div>
    </li>
  );
}

export default function ChangesPage() {
  const [items, setItems] = useState<ProposedChange[] | null>(null);
  const [done, setDone] = useState<ProposedChange[]>([]);
  const [courses, setCourses] = useState<Course[]>([]);
  const [text, setText] = useState("");
  const [course, setCourse] = useState<number | "">("");
  const [received, setReceived] = useState(toISODate(new Date()));
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<DetectResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    try {
      const [c, cs] = await Promise.all([api<{ changes: ProposedChange[] }>("/api/changes"), api<Course[]>("/api/courses")]);
      setItems(c.changes);
      setCourses(cs);
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => {
    load();
  }, []);

  async function check(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const r = await api<DetectResult>("/api/changes/detect", { method: "POST", json: { text, course_id: course || null, received } });
      setResult(r);
      setItems((list) => [...r.changes, ...(list ?? [])]);
      if (r.changes.length) setText("");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function handled(c: ProposedChange) {
    setItems((list) => list?.filter((x) => x.id !== c.id) ?? null);
    setDone((d) => [c, ...d]);
  }

  return (
    <AppShell>
      <PageHeader
        title="Changes to check"
        sub="When Canvas disagrees with your syllabus, or an announcement moves a date, it shows up here. Nothing changes until you pick an option."
      />
      <ErrorBox message={error} />
      <div className="grid gap-6 lg:grid-cols-[1fr_24rem]">
        <div>
          {items === null ? (
            <div className="h-24 animate-pulse rounded-xl bg-rule-soft" />
          ) : items.length === 0 ? (
            <div className="card text-sm text-ink-soft">
              Nothing to check. Paste an announcement to look for changes, or{" "}
              <Link href="/settings" className="link">
                sync Canvas
              </Link>
              .
            </div>
          ) : (
            <ul className="space-y-3">
              {items.map((c) => (
                <ChangeCard key={c.id} c={c} courses={courses} onDone={handled} />
              ))}
            </ul>
          )}
          {done.length > 0 && (
            <p className="mt-4 text-sm text-ink-soft">
              {done.length} handled just now.{" "}
              <Link href="/dashboard" className="link">
                Back to your dashboard
              </Link>
            </p>
          )}
        </div>

        <section className="card h-fit">
          <h2 className="h2">Check an announcement</h2>
          <p className="muted mt-0.5">Paste an email or Canvas announcement from a professor. It&apos;s read once and not saved.</p>
          <form onSubmit={check} className="mt-3 space-y-3">
            <textarea
              className="input min-h-[10rem] text-sm"
              placeholder="e.g. Midterm 2 has been moved to Thursday, Oct 15."
              value={text}
              onChange={(e) => setText(e.target.value)}
              maxLength={20000}
              aria-label="Announcement text"
            />
            <div className="flex flex-wrap gap-2">
              <select className="input h-9 flex-1 py-1 text-sm" value={course} onChange={(e) => setCourse(e.target.value ? Number(e.target.value) : "")} aria-label="Course">
                <option value="">Any course</option>
                {courses.map((k) => (
                  <option key={k.id} value={k.id}>
                    {k.code}
                  </option>
                ))}
              </select>
              <label className="flex items-center gap-1.5 text-sm text-ink-soft">
                Sent
                <input type="date" className="input h-9 w-[9.5rem] py-1 text-sm" value={received} onChange={(e) => setReceived(e.target.value)} />
              </label>
            </div>
            <button className="btn-primary w-full" disabled={busy || text.trim().length < 10}>
              {busy ? "Reading…" : "Look for changes"}
            </button>
          </form>
          {result && (
            <div className="mt-3 space-y-1 text-sm">
              <p>
                {result.changes.length
                  ? `Found ${result.changes.length} change${result.changes.length === 1 ? "" : "s"} to check.`
                  : result.already_known
                    ? "Those changes are already listed."
                    : "No changes to your deadlines found."}
              </p>
              {result.unconfirmed.length > 0 && (
                <p className="text-xs text-ink-soft">
                  Left out {result.unconfirmed.length} possible change{result.unconfirmed.length === 1 ? "" : "s"} that the message doesn&apos;t clearly state: {result.unconfirmed.join("; ")}.
                </p>
              )}
              <p className="text-xs text-ink-faint">{result.method === "rules" ? "Read without AI" : `Read by ${providerName(result.method)}, checked against the message`}</p>
            </div>
          )}
        </section>
      </div>
    </AppShell>
  );
}
