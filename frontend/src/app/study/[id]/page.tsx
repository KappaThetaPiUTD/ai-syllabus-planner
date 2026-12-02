"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { ArrowLeft, Check, Download, ExternalLink, Lightbulb, Printer, RotateCw, X } from "lucide-react";
import AppShell from "@/components/AppShell";
import { buddy } from "@/components/Buddy";
import Markdown from "@/components/Markdown";
import Mascot from "@/components/Mascot";
import TopicsPanel from "@/components/TopicsPanel";
import MaterialsPanel from "@/components/MaterialsPanel";
import { Formula, MathText } from "@/components/MathText";
import { CourseChip, DateTile, ErrorBox, TypeBadge } from "@/components/ui";
import { api, API_URL, daysUntil, fmtDate, getToken, toISODate, type CalEvent } from "@/lib/api";

interface Topic {
  name: string;
  summary: string;
  points: string[];
  formulas: { label: string; latex: string }[];
  terms: { term: string; definition: string }[];
}
interface Sheet {
  overview: string;
  covers: string[];
  covers_from_syllabus: boolean;
  topics: Topic[];
  practice: { question: string; answer: string; difficulty: "easy" | "medium" | "hard" }[];
  plan: { date: string; focus: string; tasks: string[] }[];
  tips: string[];
}
type SheetResponse = { sheet: Sheet | null; markdown: string; event: CalEvent };
type Verdict = "got" | "again";

const DIFF: Record<string, string> = {
  easy: "bg-[#E6F4EC] text-[#166B46]",
  medium: "bg-hi-soft text-[#7A6300]",
  hard: "bg-redpen-soft text-[#A82A1E]",
};

/** Per-sheet progress (practice verdicts, ticked plan tasks) kept in this browser. */
function useProgress<T>(key: string, initial: T) {
  const [value, setValue] = useState<T>(initial);
  useEffect(() => {
    try {
      const raw = localStorage.getItem(key);
      if (raw) setValue(JSON.parse(raw));
    } catch {
      /* ignore */
    }
  }, [key]);
  const update = (fn: (v: T) => T) =>
    setValue((v) => {
      const next = fn(v);
      try {
        localStorage.setItem(key, JSON.stringify(next));
      } catch {
        /* ignore */
      }
      return next;
    });
  return [value, update] as const;
}

async function fetchTex(id: string) {
  const res = await fetch(`${API_URL}/api/events/${id}/study-sheet.tex`, { headers: { Authorization: `Bearer ${getToken()}` } });
  if (!res.ok) throw new Error("Couldn't build the LaTeX file. Try again.");
  return res.text();
}

export default function StudySheetPage() {
  const { id } = useParams<{ id: string }>();
  const [event, setEvent] = useState<CalEvent | null>(null);
  const [sheet, setSheet] = useState<Sheet | null>(null);
  const [legacy, setLegacy] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [shown, setShown] = useState<Set<number>>(new Set());
  const [verdicts, setVerdicts] = useProgress<Record<number, Verdict>>(`study:${id}:practice`, {});
  const [done, setDone] = useProgress<Record<string, boolean>>(`study:${id}:plan`, {});

  function apply(r: SheetResponse) {
    setEvent(r.event);
    setSheet(r.sheet);
    setLegacy(r.markdown);
  }

  useEffect(() => {
    api<SheetResponse>(`/api/events/${id}/study-sheet`)
      .then(apply)
      .catch((e) => setError(e.message));
  }, [id]);

  async function make() {
    if ((sheet || legacy) && !window.confirm("Write a new study sheet? This one, and your progress on it, will be replaced.")) return;
    setBusy(true);
    setError(null);
    try {
      apply(await api<SheetResponse>(`/api/events/${id}/study-sheet`, { method: "POST" }));
      setShown(new Set());
      setVerdicts(() => ({}));
      setDone(() => ({}));
      buddy("done", { text: "Your study sheet is ready. You've got this." });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function downloadTex() {
    try {
      const tex = await fetchTex(id);
      const url = URL.createObjectURL(new Blob([tex], { type: "application/x-tex" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = `${event?.course_code ?? "course"}-${event?.title ?? "study-sheet"}.tex`.replace(/[^A-Za-z0-9.]+/g, "-").toLowerCase();
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function openInOverleaf() {
    try {
      const tex = await fetchTex(id);
      // Overleaf's "open a snippet" API: a form POST that creates a project from the .tex.
      const form = document.createElement("form");
      form.method = "POST";
      form.action = "https://www.overleaf.com/docs";
      form.target = "_blank";
      const field = document.createElement("textarea");
      field.name = "snip";
      field.value = tex;
      form.appendChild(field);
      form.style.display = "none";
      document.body.appendChild(form);
      form.submit();
      form.remove();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const today = toISODate(new Date());
  const days = event ? daysUntil(event.due_date) : 0;
  const practice = sheet?.practice ?? [];
  const got = practice.filter((_, i) => verdicts[i] === "got").length;
  const tasks = useMemo(() => (sheet?.plan ?? []).flatMap((p) => p.tasks.map((_, j) => `${p.date}:${j}`)), [sheet]);
  const tasksDone = tasks.filter((k) => done[k]).length;
  const allShown = practice.length > 0 && practice.every((_, i) => shown.has(i));

  const toggleShown = (i: number) =>
    setShown((s) => {
      const n = new Set(s);
      if (n.has(i)) n.delete(i);
      else n.add(i);
      return n;
    });

  return (
    <AppShell>
      <Link
        href={event ? `/courses/${event.course_id}` : "/events"}
        className="inline-flex items-center gap-1.5 text-sm font-medium text-ink-soft hover:text-ink print:hidden"
      >
        <ArrowLeft className="h-4 w-4" /> Back to course
      </Link>

      {event && (
        <header className="mt-4 flex flex-wrap items-end justify-between gap-6">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-3 text-sm text-ink-soft">
              <CourseChip code={event.course_code} color={event.course_color} />
              <TypeBadge type={event.type} />
              <span>{fmtDate(event.due_date, { weekday: "long", month: "long", day: "numeric" })}</span>
              {event.weight && <span>{event.weight} of your grade</span>}
            </div>
            <h1 className="h1 mt-2">{event.title}</h1>
          </div>
          <div className="flex items-end gap-5">
            <div className="text-right">
              <div className={`tabular font-display text-6xl font-black leading-none ${days <= 2 ? "text-redpen" : "text-ink"}`}>{Math.max(0, days)}</div>
              <div className="text-sm text-ink-soft">{days === 0 ? "it's today" : days < 0 ? "days ago" : days === 1 ? "day left" : "days left"}</div>
            </div>
          </div>
        </header>
      )}

      {(sheet || legacy) && (
        <div className="mt-6 flex flex-wrap items-center gap-2 border-y border-rule py-3 print:hidden">
          {sheet && (
            <nav className="mr-auto flex flex-wrap gap-1 text-sm" aria-label="Sections">
              {[
                ["#overview", "Overview"],
                ["#ideas", "Key ideas"],
                ["#practice", `Practice ${got}/${practice.length}`],
                ["#plan", `Plan ${tasksDone}/${tasks.length}`],
              ].map(([href, label]) => (
                <a key={href} href={href} className="rounded-md px-2.5 py-1 font-semibold text-ink-soft hover:bg-rule-soft hover:text-ink">
                  {label}
                </a>
              ))}
            </nav>
          )}
          <button className="btn-secondary py-1.5" onClick={() => window.print()}>
            <Printer className="h-4 w-4" /> Print
          </button>
          {sheet && (
            <>
              <button className="btn-secondary py-1.5" onClick={downloadTex} title="LaTeX source of this sheet">
                <Download className="h-4 w-4" /> .tex
              </button>
              <button className="btn-secondary py-1.5" onClick={openInOverleaf} title="Opens the LaTeX version in Overleaf (free account) as a PDF">
                <ExternalLink className="h-4 w-4" /> Open in Overleaf
              </button>
            </>
          )}
          <button className="btn-ghost py-1.5" onClick={make} disabled={busy}>
            <RotateCw className="h-4 w-4" /> New version
          </button>
        </div>
      )}

      <div className="mt-4">
        <ErrorBox message={error} />
      </div>

      {event && busy && (
        <div className="card mt-4 py-14 text-center">
          <Mascot className="mx-auto h-20 w-20" animated mood="reading" />
          <p className="mt-3 font-semibold">Reading the syllabus and writing your study sheet…</p>
          <p className="muted mt-1">This takes about 20 to 40 seconds.</p>
        </div>
      )}

      {event && !busy && !sheet && !legacy && (
        <div className="card mt-4 py-12 text-center">
          <Mascot className="mx-auto h-20 w-20" animated />
          <h2 className="mt-3 font-display text-3xl font-extrabold">Make a study sheet</h2>
          <p className="mx-auto mt-2 max-w-md text-ink-soft">
            What this {event.type} covers according to the syllabus, the key ideas and formulas, practice questions you can check yourself on,
            and a plan for each day until {fmtDate(event.due_date, { weekday: "long" })}.
          </p>
          <button className="btn-primary mt-6" onClick={make}>
            Write my study sheet
          </button>
        </div>
      )}

      {!busy && legacy && !sheet && (
        <section className="card mt-4 max-w-3xl p-6">
          <p className="mb-4 rounded-lg bg-hi-soft px-3 py-2 text-sm text-[#5C4A00]">
            This sheet was made before the new layout. Click <b>New version</b> for practice questions you can check off, a study plan and LaTeX export.
          </p>
          <Markdown text={legacy} size="md" />
        </section>
      )}

      {!busy && sheet && (
        <div className="mt-6 space-y-12">
          {/* ---------- Overview ---------- */}
          <section id="overview" className="scroll-mt-6">
            {sheet.overview && (
              <p className="max-w-3xl border-l-4 border-hi pl-4 text-lg leading-relaxed">
                <MathText text={sheet.overview} />
              </p>
            )}
            {sheet.covers.length > 0 && (
              <div className="mt-5">
                <h2 className="text-sm font-bold">
                  What it covers{" "}
                  <span className="font-normal text-ink-soft">
                    {sheet.covers_from_syllabus ? "(from the syllabus)" : "(best guess: the syllabus doesn't say exactly)"}
                  </span>
                </h2>
                <ul className="mt-2 flex flex-wrap gap-2">
                  {sheet.covers.map((c) => (
                    <li key={c} className="rounded-md border border-rule bg-white px-2.5 py-1 text-sm">
                      <MathText text={c} />
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </section>

          {/* ---------- Key ideas ---------- */}
          {sheet.topics.length > 0 && (
            <section id="ideas" className="scroll-mt-6">
              <h2 className="font-display text-3xl font-extrabold">Key ideas</h2>
              <div className="mt-4 gap-4 md:columns-2 print:columns-1">
                {sheet.topics.map((t) => (
                  <article key={t.name} className="card mb-4 break-inside-avoid">
                    <h3 className="text-lg font-bold">
                      <MathText text={t.name} />
                    </h3>
                    {t.summary && (
                      <p className="mt-1 text-[15px] text-ink-soft">
                        <MathText text={t.summary} />
                      </p>
                    )}
                    {t.points.length > 0 && (
                      <ul className="mt-3 list-disc space-y-1 pl-5 text-[15px] marker:text-ink-faint">
                        {t.points.map((p, i) => (
                          <li key={i}>
                            <MathText text={p} />
                          </li>
                        ))}
                      </ul>
                    )}
                    {t.formulas.map((f, i) => (
                      <div key={i} className="mt-3 rounded-lg border-l-4 border-brand-600 bg-paper px-3 py-2">
                        {f.label && <div className="text-xs font-semibold text-ink-soft">{f.label}</div>}
                        <Formula tex={f.latex} />
                      </div>
                    ))}
                    {t.terms.length > 0 && (
                      <dl className="mt-3 space-y-1.5 border-t border-rule-soft pt-3 text-sm">
                        {t.terms.map((x) => (
                          <div key={x.term}>
                            <dt className="inline font-bold">{x.term}: </dt>
                            <dd className="inline text-ink-soft">
                              <MathText text={x.definition} />
                            </dd>
                          </div>
                        ))}
                      </dl>
                    )}
                  </article>
                ))}
              </div>
            </section>
          )}

          {/* ---------- Practice ---------- */}
          {practice.length > 0 && (
            <section id="practice" className="scroll-mt-6">
              <div className="flex flex-wrap items-end justify-between gap-3">
                <div>
                  <h2 className="font-display text-3xl font-extrabold">Practice questions</h2>
                  <p className="muted mt-1">Try each one first, then check the answer and mark how you did.</p>
                </div>
                <button className="btn-ghost py-1.5 print:hidden" onClick={() => setShown(allShown ? new Set() : new Set(practice.map((_, i) => i)))}>
                  {allShown ? "Hide all answers" : "Show all answers"}
                </button>
              </div>
              <div className="mt-3 flex items-center gap-3 print:hidden">
                <div className="h-2 flex-1 overflow-hidden rounded-full bg-rule-soft">
                  <div className="h-2 rounded-full bg-[#1F8A5B] transition-all" style={{ width: `${(got / practice.length) * 100}%` }} />
                </div>
                <span className="tabular text-sm text-ink-soft">
                  {got} of {practice.length} got it
                </span>
              </div>
              <ol className="mt-4 space-y-3">
                {practice.map((q, i) => {
                  const v = verdicts[i];
                  const open = shown.has(i);
                  return (
                    <li
                      key={i}
                      className={`card break-inside-avoid p-4 ${v === "got" ? "border-[#1F8A5B]/40" : v === "again" ? "border-hi-deep" : ""}`}
                    >
                      <div className="flex items-start gap-3">
                        <span className="tabular mt-0.5 font-display text-xl font-extrabold text-ink-faint">{i + 1}</span>
                        <div className="min-w-0 flex-1">
                          <div className="flex items-start gap-3">
                            <p className="min-w-0 flex-1 text-[15px] font-semibold">
                              <MathText text={q.question} />
                            </p>
                            <span className={`shrink-0 rounded-md px-1.5 py-0.5 text-xs font-semibold capitalize ${DIFF[q.difficulty]}`}>{q.difficulty}</span>
                          </div>
                          <div className={`${open ? "block" : "hidden"} mt-3 rounded-lg bg-paper px-3 py-2 text-[15px] print:block`}>
                            <MathText text={q.answer} />
                          </div>
                          <div className="mt-3 flex flex-wrap items-center gap-2 print:hidden">
                            <button className="btn-secondary py-1 text-xs" onClick={() => toggleShown(i)} aria-expanded={open}>
                              {open ? "Hide answer" : "Show answer"}
                            </button>
                            {open && (
                              <>
                                <button
                                  className={`btn py-1 text-xs ${v === "got" ? "bg-[#1F8A5B] text-white" : "border border-rule bg-white text-ink hover:border-ink-faint"}`}
                                  aria-pressed={v === "got"}
                                  onClick={() => setVerdicts((m) => ({ ...m, [i]: "got" }))}
                                >
                                  <Check className="h-3.5 w-3.5" /> Got it
                                </button>
                                <button
                                  className={`btn py-1 text-xs ${v === "again" ? "bg-hi text-ink" : "border border-rule bg-white text-ink hover:border-ink-faint"}`}
                                  aria-pressed={v === "again"}
                                  onClick={() => setVerdicts((m) => ({ ...m, [i]: "again" }))}
                                >
                                  <X className="h-3.5 w-3.5" /> Review again
                                </button>
                              </>
                            )}
                          </div>
                        </div>
                      </div>
                    </li>
                  );
                })}
              </ol>
            </section>
          )}

          {/* ---------- Plan ---------- */}
          {sheet.plan.length > 0 && (
            <section id="plan" className="scroll-mt-6">
              <h2 className="font-display text-3xl font-extrabold">Study plan</h2>
              <p className="muted mt-1">Tick tasks off as you go. Your progress is saved on this device.</p>
              <ol className="mt-4 max-w-3xl">
                {sheet.plan.map((p, i) => {
                  const isToday = p.date === today;
                  const past = p.date < today;
                  const exam = event && p.date === event.due_date;
                  return (
                    <li key={p.date} className="relative flex gap-4 pb-5 last:pb-0">
                      {i < sheet.plan.length - 1 && <span className="absolute left-6 top-16 h-[calc(100%-4rem)] w-px bg-rule" aria-hidden />}
                      <DateTile date={p.date} tone={exam ? "urgent" : past ? "muted" : "default"} />
                      <div className={`min-w-0 flex-1 rounded-xl border p-3.5 ${isToday ? "border-hi-deep bg-hi-soft/40" : "border-rule bg-white"} ${past ? "opacity-60" : ""}`}>
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-bold">
                            <MathText text={p.focus} />
                          </span>
                          {isToday && <span className="rounded bg-hi px-1.5 text-xs font-bold">Today</span>}
                          {exam && <span className="rounded bg-redpen px-1.5 text-xs font-bold text-white">Exam day</span>}
                        </div>
                        <ul className="mt-2 space-y-1.5">
                          {p.tasks.map((t, j) => {
                            const key = `${p.date}:${j}`;
                            return (
                              <li key={key}>
                                <label className="flex cursor-pointer items-start gap-2.5 text-[15px]">
                                  <input
                                    type="checkbox"
                                    className="mt-1 h-4 w-4 shrink-0 accent-[#18203A]"
                                    checked={!!done[key]}
                                    onChange={() => setDone((d) => ({ ...d, [key]: !d[key] }))}
                                  />
                                  <span className={done[key] ? "text-ink-faint line-through" : ""}>
                                    <MathText text={t} />
                                  </span>
                                </label>
                              </li>
                            );
                          })}
                        </ul>
                      </div>
                    </li>
                  );
                })}
              </ol>
            </section>
          )}

          {sheet.tips.length > 0 && (
            <section className="max-w-3xl rounded-xl border border-rule bg-white p-5">
              <h2 className="flex items-center gap-2 font-bold">
                <Lightbulb className="h-4 w-4 text-hi-deep" /> Tips for this {event?.type}
              </h2>
              <ul className="mt-2 list-disc space-y-1 pl-5 text-[15px] marker:text-ink-faint">
                {sheet.tips.map((t, i) => (
                  <li key={i}>
                    <MathText text={t} />
                  </li>
                ))}
              </ul>
            </section>
          )}

          <p className="border-t border-rule-soft pt-3 text-xs text-ink-faint">
            Written by AI from your syllabus. Check it against your notes and the textbook.
          </p>
        </div>
      )}
      {event && days >= 0 && <TopicsPanel event={event} />}
      {event && days >= 0 && <MaterialsPanel event={event} />}
    </AppShell>
  );
}
