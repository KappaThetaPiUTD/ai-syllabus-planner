"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import { ArrowLeft, FileText, Pencil, Plus, Quote, RotateCw } from "lucide-react";
import CourseForm from "@/components/CourseForm";
import ReviewQueue from "@/components/ReviewQueue";
import { buddy } from "@/components/Buddy";
import Mascot from "@/components/Mascot";
import { ConfidenceBadge, ErrorBox, Modal } from "@/components/ui";
import { api, EVENT_TYPES, providerName, toISODate, type CalEvent, type Course, type EventType, type Syllabus } from "@/lib/api";

type Row = CalEvent & { dirty?: boolean; keep: boolean };

/** The extracted-events review page: the student checks and fixes what the AI found. */
export default function ReviewPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [syl, setSyl] = useState<Syllabus | null>(null);
  const [rows, setRows] = useState<Row[]>([]);
  // Found items that go on the calendar but not the to-do list: dated before the upload, or school dates.
  const [calendarOnly, setCalendarOnly] = useState<CalEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [showText, setShowText] = useState(false);
  const [filter, setFilter] = useState<"all" | "low">("all");

  const [course, setCourse] = useState<Course | null>(null);
  const [editingCourse, setEditingCourse] = useState(false);

  /** After a review fix, refresh just what it touched so unsaved edits in the table survive. */
  async function refreshFrom(item: { kind: string; event_id: number | null }) {
    if (item.kind === "event" && item.event_id) {
      const fresh = await api<Syllabus>(`/api/syllabi/${id}`);
      const ev = fresh.events?.find((e) => e.id === item.event_id);
      if (ev) setRows((r) => r.map((row) => (row.id === ev.id ? { ...ev, keep: row.keep } : row)));
    } else if (item.kind === "course" || item.kind === "category") {
      if (syl) api<Course>(`/api/courses/${syl.course_id}`).then(setCourse).catch(() => {});
    }
  }

  async function load() {
    try {
      const s = await api<Syllabus>(`/api/syllabi/${id}`);
      setSyl(s);
      api<Course>(`/api/courses/${s.course_id}`).then(setCourse).catch(() => setCourse(null));
      setRows((s.events ?? []).filter((e) => e.listing === "deadline").map((e) => ({ ...e, keep: true })));
      setCalendarOnly((s.events ?? []).filter((e) => e.listing !== "deadline"));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  useEffect(() => {
    load();
  }, [id]);

  function update(i: number, patch: Partial<Row>) {
    setRows((r) => r.map((row, j) => (j === i ? { ...row, ...patch, dirty: true } : row)));
  }

  async function addRow() {
    if (!syl) return;
    const e = await api<CalEvent>("/api/events", {
      method: "POST",
      json: { course_id: syl.course_id, title: "New item", type: "homework", due_date: toISODate(new Date()), confirmed: false },
    });
    setRows((r) => [...r, { ...e, keep: true, dirty: true }]);
  }

  /** An item dated before the upload that the student still has to do: move it onto the to-do list. */
  async function track(e: CalEvent) {
    try {
      const fresh = await api<CalEvent>(`/api/events/${e.id}`, { method: "PATCH", json: { listing: "deadline" } });
      setCalendarOnly((c) => c.filter((x) => x.id !== e.id));
      setRows((r) => [...r, { ...fresh, keep: true }].sort((a, b) => a.due_date.localeCompare(b.due_date)));
    } catch (err) {
      setError((err as Error).message);
    }
  }

  async function saveAll() {
    setSaving(true);
    setError(null);
    try {
      for (const r of rows) {
        if (!r.keep) {
          await api(`/api/events/${r.id}`, { method: "DELETE" });
        } else if (r.dirty) {
          await api(`/api/events/${r.id}`, {
            method: "PATCH",
            json: {
              title: r.title,
              type: r.type,
              due_date: r.due_date,
              due_time: r.due_time || null,
              description: r.description,
              weight: r.weight,
            },
          });
        }
      }
      const keepIds = rows.filter((r) => r.keep).map((r) => r.id);
      await api(`/api/syllabi/${id}/confirm`, { method: "POST", json: { event_ids: keepIds } });
      // Manually added rows aren't linked to the syllabus, so confirm them directly.
      for (const r of rows) if (r.keep && r.syllabus_id === null) await api(`/api/events/${r.id}`, { method: "PATCH", json: { confirmed: true } });
      buddy("done", { text: `Saved ${keepIds.length} deadlines. They're on your calendar now.` });
      router.push("/calendar");
    } catch (e) {
      setError((e as Error).message);
      setSaving(false);
    }
  }

  async function reprocess(force = false) {
    if (!force && !window.confirm("Run extraction again? Items from this syllabus that you haven't confirmed will be replaced.")) return;
    setError(null);
    try {
      await api(`/api/syllabi/${id}/reprocess${force ? "?force=true" : ""}`, { method: "POST" });
    } catch (e) {
      setError((e as Error).message);
      return;
    }
    setSyl((s) => (s ? { ...s, status: "processing" } : s));
    const poll = setInterval(async () => {
      try {
        const s = await api<Syllabus>(`/api/syllabi/${id}`);
        if (s.status === "review" || s.status === "failed" || s.status === "rejected") {
          clearInterval(poll);
          if (s.status === "failed") setError(s.error);
          load();
        }
      } catch {
        /* keep polling */
      }
    }, 1500);
  }

  if (!syl) {
    return (
      <AppShell>
        <ErrorBox message={error} />
        {!error && <p className="muted">Loading…</p>}
      </AppShell>
    );
  }

  const kept = rows.filter((r) => r.keep).length;
  const low = rows.filter((r) => r.confidence < 0.7).length;
  const shown = rows.map((r, i) => [r, i] as const).filter(([r]) => filter === "all" || r.confidence < 0.7);

  return (
    <AppShell>
      <Link href={`/courses/${syl.course_id}`} className="inline-flex items-center gap-1.5 text-sm font-medium text-ink-soft hover:text-ink">
        <ArrowLeft className="h-4 w-4" /> Back to course
      </Link>
      <div className="mt-4 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="h1">Check the deadlines</h1>
          <p className="mt-2 flex flex-wrap items-center gap-x-2 text-[15px] text-ink-soft">
            <FileText className="h-4 w-4" /> {syl.filename}
            <span>
              {rows.length + calendarOnly.length} found by {providerName(syl.method)}
              {calendarOnly.length > 0 && ` (${rows.length} to do, ${calendarOnly.length} calendar only)`}
              {syl.status === "confirmed" && ", already confirmed"}
            </span>
          </p>
        </div>
        <div className="flex gap-2">
          <button className="btn-secondary" onClick={() => setShowText((s) => !s)} aria-pressed={showText}>
            {showText ? "Hide" : "Show"} syllabus text
          </button>
          <button className="btn-secondary" onClick={() => reprocess()}>
            <RotateCw className="h-4 w-4" /> Run again
          </button>
        </div>
      </div>

      <div className="mt-5 space-y-3">
        {syl.status === "rejected" && (
          <div className="flex flex-wrap items-center gap-4 rounded-lg border border-hi-deep/40 bg-hi-soft px-4 py-3 text-sm text-[#5C4A00]">
            <Mascot className="h-10 w-10 shrink-0" mood="sleepy" />
            <span className="min-w-0 flex-1">
              <b className="text-ink">This doesn&apos;t look like a syllabus.</b> {syl.error}
            </span>
            <button className="btn-secondary" onClick={() => reprocess(true)}>
              It is a syllabus, read it anyway
            </button>
          </div>
        )}
        {syl.status === "processing" && (
          <div className="flex items-center gap-2 rounded-xl border border-brand-200 bg-brand-50 px-4 py-3 text-sm font-medium text-brand-800">
            <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-brand-700 border-t-transparent" /> Reading the syllabus again…
          </div>
        )}
        {syl.status !== "rejected" && syl.status !== "processing" && <ReviewQueue syllabusId={syl.id} onChange={refreshFrom} />}
        {course && syl.status !== "rejected" && syl.status !== "processing" && (
          <div className="flex flex-wrap items-center gap-x-6 gap-y-2 rounded-lg border border-rule bg-white px-4 py-3 text-sm">
            <span className="h-8 w-1.5 shrink-0 rounded-full" style={{ background: course.color }} />
            <div className="min-w-0">
              <div className="font-bold">
                {course.code}
                {course.name && <span className="font-normal text-ink-soft">: {course.name}</span>}
              </div>
              <div className="text-ink-soft">
                {[course.instructor, course.semester, course.school, course.location, course.meeting_times].filter(Boolean).join(", ") ||
                  "No professor, semester or room found in the syllabus."}
              </div>
            </div>
            <span className="text-xs text-ink-faint">Filled in from the syllabus</span>
            <button className="btn-ghost ml-auto py-1.5" onClick={() => setEditingCourse(true)}>
              <Pencil className="h-4 w-4" /> Edit course
            </button>
          </div>
        )}
        {syl.summary && (
          <div className="rounded-lg border-l-4 border-ink bg-white px-4 py-3 text-sm text-ink">
            <b>Summary.</b> {syl.summary}
          </div>
        )}
        <ErrorBox message={error} />
      </div>

      <div className={`mt-5 grid gap-6 ${showText ? "xl:grid-cols-[1fr_24rem]" : ""}`}>
        <div className="min-w-0 space-y-6">
        <section className="card p-0">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-rule px-4 py-3">
            <div className="seg">
              <button aria-pressed={filter === "all"} onClick={() => setFilter("all")}>
                All <span className="tabular text-ink-faint">{rows.length}</span>
              </button>
              <button aria-pressed={filter === "low"} onClick={() => setFilter("low")}>
                Needs a look <span className="tabular text-ink-faint">{low}</span>
              </button>
            </div>
            <button className="btn-ghost py-1.5" onClick={addRow}>
              <Plus className="h-4 w-4" /> Add a missing item
            </button>
          </div>
          {rows.length === 0 ? (
            <div className="px-6 py-14 text-center text-ink-soft">
              {calendarOnly.length > 0
                ? "Nothing here is still to do: everything found is dated before you uploaded this syllabus or is a school date. Those are listed below and go on your calendar."
                : "No dated items were found."}{" "}
              {syl.text_length === 0 && "This PDF has no selectable text, so it may be a scan."}
            </div>
          ) : (
            <div className="divide-y divide-rule-soft">
              {shown.map(([r, i]) => {
                const unsure = r.confidence < 0.7 && r.keep;
                return (
                  <div key={r.id} className={`relative px-4 py-4 transition-opacity ${r.keep ? "" : "bg-paper opacity-50"}`}>
                    {unsure && <span className="absolute inset-y-0 left-0 w-1 bg-hi-deep" aria-hidden />}
                    <div className="flex flex-wrap items-center gap-2">
                      <input
                        type="checkbox"
                        className="h-4 w-4 accent-[#18203A]"
                        checked={r.keep}
                        onChange={(e) => update(i, { keep: e.target.checked })}
                        aria-label={`Keep ${r.title}`}
                        title="Keep this item"
                      />
                      <input className="input min-w-[12rem] flex-1 font-semibold" value={r.title} onChange={(e) => update(i, { title: e.target.value })} aria-label="Title" />
                      <select className="input w-auto capitalize" value={r.type} onChange={(e) => update(i, { type: e.target.value as EventType })} aria-label="Type">
                        {EVENT_TYPES.map((t) => (
                          <option key={t}>{t}</option>
                        ))}
                      </select>
                      <input type="date" className="input w-auto" value={r.due_date} onChange={(e) => update(i, { due_date: e.target.value })} aria-label="Due date" />
                      <input type="time" className="input w-auto" value={r.due_time?.slice(0, 5) ?? ""} onChange={(e) => update(i, { due_time: e.target.value || null })} aria-label="Due time" />
                      <ConfidenceBadge value={r.confidence} />
                    </div>
                    <div className="mt-2 flex flex-wrap gap-2 pl-6">
                      <input className="input flex-1 py-1.5 text-xs" placeholder="Details or material covered" value={r.description} onChange={(e) => update(i, { description: e.target.value })} />
                      <input className="input w-24 py-1.5 text-xs" placeholder="Weight" value={r.weight} onChange={(e) => update(i, { weight: e.target.value })} />
                    </div>
                    {r.source_text && (
                      <div className="mt-2 flex gap-1.5 pl-6 text-xs text-ink-soft">
                        <Quote className="mt-0.5 h-3 w-3 shrink-0 text-ink-faint" />
                        <span className="italic">{r.source_text}</span>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
          <div className="sticky bottom-0 flex flex-wrap items-center justify-between gap-3 rounded-b-2xl border-t border-rule bg-white/95 px-4 py-3 backdrop-blur">
            <span className="text-sm text-ink-soft">
              <b className="tabular text-ink">{kept}</b> of {rows.length} will be saved
            </span>
            <button className="btn-primary" disabled={saving} onClick={saveAll}>
              {saving ? "Saving…" : `Confirm ${kept} deadline${kept === 1 ? "" : "s"}`}
            </button>
          </div>
        </section>

        {calendarOnly.length > 0 && (
          <section className="card p-0">
            <div className="border-b border-rule px-4 py-3">
              <h2 className="h2">On your calendar only</h2>
              <p className="mt-1 text-sm text-ink-soft">
                Dated before you uploaded this syllabus, or school dates like holidays. They show on your calendar but not in your deadlines. If you
                still have to turn one in, track it.
              </p>
            </div>
            <ul className="divide-y divide-rule-soft">
              {calendarOnly.map((e) => (
                <li key={e.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5 text-sm">
                  <span className="tabular w-24 shrink-0 text-ink-soft">{e.due_date}</span>
                  <span className="min-w-0 flex-1 font-semibold">{e.title}</span>
                  <span className="text-xs text-ink-faint">{e.listing === "earlier" ? "Before upload" : "School date"}</span>
                  {e.listing === "earlier" && (
                    <button className="btn-ghost py-1" onClick={() => track(e)}>
                      Track as a deadline
                    </button>
                  )}
                </li>
              ))}
            </ul>
          </section>
        )}
        </div>

        {showText && (
          <section className="card max-h-[80vh] overflow-y-auto xl:sticky xl:top-6">
            <h2 className="h2 mb-2">Syllabus text</h2>
            <pre className="whitespace-pre-wrap font-sans text-xs leading-relaxed text-ink-soft">{syl.text || "(no selectable text)"}</pre>
          </section>
        )}
      </div>
      <Modal open={editingCourse} onClose={() => setEditingCourse(false)} title="Edit course">
        {course && (
          <CourseForm
            course={course}
            onCancel={() => setEditingCourse(false)}
            onSaved={(c) => {
              setCourse(c);
              setEditingCourse(false);
            }}
          />
        )}
      </Modal>
    </AppShell>
  );
}
