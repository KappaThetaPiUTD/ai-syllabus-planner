"use client";

import Link from "next/link";
import { useState } from "react";
import { BookOpenCheck } from "lucide-react";
import { api, EVENT_TYPES, type CalEvent, type Course, type EventType } from "@/lib/api";
import { ErrorBox } from "./ui";

interface Props {
  courses: Course[];
  event?: CalEvent | null; // undefined/null = create
  defaultCourseId?: number;
  defaultDate?: string;
  onSaved: (e: CalEvent) => void;
  onDeleted?: (id: number) => void;
  onCancel: () => void;
}

/** Create or edit a single deadline. Used on the review page, deadlines list, and calendar. */
export default function EventForm({ courses, event, defaultCourseId, defaultDate, onSaved, onDeleted, onCancel }: Props) {
  const [form, setForm] = useState({
    course_id: event?.course_id ?? defaultCourseId ?? courses[0]?.id ?? 0,
    title: event?.title ?? "",
    type: (event?.type ?? "homework") as EventType,
    due_date: event?.due_date ?? defaultDate ?? "",
    due_time: event?.due_time?.slice(0, 5) ?? "",
    description: event?.description ?? "",
    weight: event?.weight ?? "",
    est_hours: event?.est_hours ? String(event.est_hours) : "",
  });
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const set = (k: keyof typeof form, v: string | number) => setForm((f) => ({ ...f, [k]: v }));

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError(null);
    const payload = { ...form, due_time: form.due_time || null, est_hours: form.est_hours ? Number(form.est_hours) : null };
    try {
      const saved = event
        ? await api<CalEvent>(`/api/events/${event.id}`, { method: "PATCH", json: payload })
        : await api<CalEvent>("/api/events", { method: "POST", json: { ...payload, confirmed: true } });
      onSaved(saved);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  // Deadlines list or calendar only (see CalEvent.listing).
  async function setListing(json: Partial<CalEvent>) {
    if (!event) return;
    setSaving(true);
    setError(null);
    try {
      onSaved(await api<CalEvent>(`/api/events/${event.id}`, { method: "PATCH", json }));
    } catch (err) {
      setError((err as Error).message);
      setSaving(false);
    }
  }

  async function remove() {
    if (!event) return;
    setSaving(true);
    try {
      await api(`/api/events/${event.id}`, { method: "DELETE" });
      onDeleted?.(event.id);
    } catch (err) {
      setError((err as Error).message);
      setSaving(false);
    }
  }

  return (
    <form onSubmit={save} className="space-y-4">
      <ErrorBox message={error} />
      {event?.listing === "earlier" && (
        <div className="rounded-lg border border-rule bg-paper p-3 text-sm">
          {event.completed ? (
            <p>Due before you added it, and marked turned in. It&apos;s on your calendar only.</p>
          ) : (
            <>
              <p>
                This was due before you added it, so it&apos;s on your calendar only, not in your deadlines.{" "}
                <b>Haven&apos;t turned it in?</b> Add it to your deadlines and it shows as overdue.
              </p>
              <div className="mt-2 flex flex-wrap gap-2">
                <button type="button" className="btn-primary py-1.5" disabled={saving} onClick={() => setListing({ listing: "deadline", completed: false })}>
                  Still to do
                </button>
                <button type="button" className="btn-secondary py-1.5" disabled={saving} onClick={() => setListing({ completed: true })}>
                  I turned it in
                </button>
              </div>
            </>
          )}
        </div>
      )}
      {event?.listing === "calendar" && (
        <div className="flex flex-wrap items-center gap-3 rounded-lg border border-rule bg-paper p-3 text-sm">
          <p className="flex-1">A school calendar date, so it&apos;s on your calendar only.</p>
          <button type="button" className="btn-secondary py-1.5" disabled={saving} onClick={() => setListing({ listing: "deadline" })}>
            Track it as a deadline
          </button>
        </div>
      )}
      <div>
        <label className="label">Title</label>
        <input className="input" required value={form.title} onChange={(e) => set("title", e.target.value)} placeholder="Exam 1" />
      </div>
      <div className="grid grid-cols-2 gap-3">
        <div>
          <label className="label">Course</label>
          <select className="input" value={form.course_id} onChange={(e) => set("course_id", Number(e.target.value))}>
            {courses.map((c) => (
              <option key={c.id} value={c.id}>
                {c.code}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="label">Type</label>
          <select className="input capitalize" value={form.type} onChange={(e) => set("type", e.target.value)}>
            {EVENT_TYPES.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="label">Due date</label>
          <input type="date" required className="input" value={form.due_date} onChange={(e) => set("due_date", e.target.value)} />
        </div>
        <div>
          <label className="label">Due time (optional)</label>
          <input type="time" className="input" value={form.due_time} onChange={(e) => set("due_time", e.target.value)} />
        </div>
      </div>
      <div>
        <label className="label">Details / material covered</label>
        <textarea className="input" rows={3} value={form.description} onChange={(e) => set("description", e.target.value)} placeholder="Chapters 1 through 5" />
      </div>
      <div className="grid grid-cols-2 gap-3">
        <div>
          <label className="label">Grade weight (optional)</label>
          <input className="input" value={form.weight} onChange={(e) => set("weight", e.target.value)} placeholder="20%" />
        </div>
        <div>
          <label className="label">Hours it&apos;ll take (optional)</label>
          <input
            className="input"
            type="number"
            min="0.25"
            max="200"
            step="0.25"
            value={form.est_hours}
            onChange={(e) => set("est_hours", e.target.value)}
            placeholder="We'll estimate"
          />
        </div>
      </div>
      {event && (event.type === "exam" || event.type === "quiz") && (
        <Link href={`/study/${event.id}`} className="flex items-center gap-3 rounded-lg border border-rule p-3 text-sm hover:bg-paper">
          <BookOpenCheck className="h-5 w-5 shrink-0 text-brand-600" />
          <span className="flex-1">
            <b>{event.has_study_sheet ? "Open the study sheet" : "Make a study sheet"}</b>
            <span className="block text-xs text-ink-soft">What it covers, key ideas, practice questions and a study plan.</span>
          </span>
        </Link>
      )}
      {event?.source_text && (
        <div className="rounded-xl border-l-4 border-hi bg-paper p-3 text-xs text-ink-soft">
          <div className="mb-1 font-bold text-ink">From the syllabus</div>
          <span className="italic">{event.source_text}</span>
        </div>
      )}
      <div className="flex items-center justify-between gap-2 pt-2">
        {event && onDeleted ? (
          <span className="flex flex-wrap items-center gap-2">
            <button type="button" className="btn-danger" onClick={remove} disabled={saving}>
              Delete
            </button>
            {event.listing === "deadline" && (
              <button
                type="button"
                className="btn-ghost px-2 text-sm"
                title="Keep it on your calendar but out of your deadlines and study plan"
                onClick={() => setListing({ listing: "calendar" })}
                disabled={saving}
              >
                Calendar only
              </button>
            )}
          </span>
        ) : (
          <span />
        )}
        <div className="flex gap-2">
          <button type="button" className="btn-secondary" onClick={onCancel}>
            Cancel
          </button>
          <button className="btn-primary" disabled={saving || !form.course_id}>
            {saving ? "Saving…" : "Save"}
          </button>
        </div>
      </div>
    </form>
  );
}
