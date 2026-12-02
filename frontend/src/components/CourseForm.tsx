"use client";

import { useState } from "react";
import { api, type Course } from "@/lib/api";
import { ErrorBox } from "./ui";

export const COLORS = ["#2440C9", "#D93A2B", "#E0A100", "#1F8A5B", "#0E8A9A", "#7A3FD1", "#C2307A", "#18203A"];

const EXTRA = [
  ["instructor_email", "Instructor email", "prof@school.edu"],
  ["location", "Room", "ECSS 2.410"],
  ["meeting_times", "Class meets", "Tue/Thu 10:00–11:15 AM"],
  ["office_hours", "Office hours", "Wed 2–4 PM, ECSS 3.405"],
] as const;

export default function CourseForm({ course, onSaved, onCancel }: { course?: Course; onSaved: (c: Course) => void; onCancel: () => void }) {
  const [form, setForm] = useState({
    code: course?.code ?? "",
    name: course?.name ?? "",
    instructor: course?.instructor ?? "",
    semester: course?.semester ?? "",
    school: course?.school ?? "",
    instructor_email: course?.instructor_email ?? "",
    location: course?.location ?? "",
    meeting_times: course?.meeting_times ?? "",
    office_hours: course?.office_hours ?? "",
    description: course?.description ?? "",
    color: course?.color ?? COLORS[Math.floor(Math.random() * COLORS.length)],
  });
  const [more, setMore] = useState(Boolean(course));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof form, v: string) => setForm((f) => ({ ...f, [k]: v }));

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const saved = course
        ? await api<Course>(`/api/courses/${course.id}`, { method: "PUT", json: form })
        : await api<Course>("/api/courses", { method: "POST", json: form });
      onSaved(saved);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-4">
      <ErrorBox message={error} />
      <div className="grid grid-cols-2 gap-3">
        <div>
          <label className="label" htmlFor="cf-code">
            Course code
          </label>
          <input id="cf-code" className="input" required value={form.code} onChange={(e) => set("code", e.target.value)} placeholder="CS 3345" />
        </div>
        <div>
          <label className="label" htmlFor="cf-sem">
            Semester
          </label>
          <input id="cf-sem" className="input" value={form.semester} onChange={(e) => set("semester", e.target.value)} placeholder="Fall 2026" />
        </div>
      </div>
      <div>
        <label className="label" htmlFor="cf-name">
          Course name
        </label>
        <input id="cf-name" className="input" value={form.name} onChange={(e) => set("name", e.target.value)} placeholder="Data Structures" />
      </div>
      <div className="grid grid-cols-2 gap-3">
        <div>
          <label className="label" htmlFor="cf-school">
            School
          </label>
          <input id="cf-school" className="input" value={form.school} onChange={(e) => set("school", e.target.value)} placeholder="UT Dallas" />
        </div>
        <div>
          <label className="label" htmlFor="cf-inst">
            Instructor
          </label>
          <input id="cf-inst" className="input" value={form.instructor} onChange={(e) => set("instructor", e.target.value)} />
        </div>
      </div>

      {more ? (
        <>
          <div className="grid grid-cols-2 gap-3">
            {EXTRA.map(([k, label, ph]) => (
              <div key={k}>
                <label className="label" htmlFor={`cf-${k}`}>
                  {label}
                </label>
                <input id={`cf-${k}`} className="input" value={form[k]} onChange={(e) => set(k, e.target.value)} placeholder={ph} />
              </div>
            ))}
          </div>
          <div>
            <label className="label" htmlFor="cf-desc">
              About the course
            </label>
            <textarea id="cf-desc" className="input" rows={2} value={form.description} onChange={(e) => set("description", e.target.value)} />
          </div>
        </>
      ) : (
        <button type="button" className="text-sm font-semibold text-brand-600 hover:underline" onClick={() => setMore(true)}>
          Add room, class times, office hours…
        </button>
      )}

      <div>
        <span className="label">Color</span>
        <div className="flex flex-wrap gap-2">
          {COLORS.map((c) => (
            <button
              type="button"
              key={c}
              onClick={() => set("color", c)}
              className={`h-8 w-8 rounded-lg ring-offset-2 transition ${form.color === c ? "ring-2 ring-ink" : "hover:scale-110"}`}
              style={{ background: c }}
              aria-label={`Color ${c}`}
              aria-pressed={form.color === c}
            />
          ))}
        </div>
      </div>
      <p className="text-xs text-ink-soft">Anything you leave blank is filled in from the syllabus when you upload it.</p>
      <div className="flex justify-end gap-2">
        <button type="button" className="btn-secondary" onClick={onCancel}>
          Cancel
        </button>
        <button className="btn-primary" disabled={busy}>
          {course ? "Save" : "Add course"}
        </button>
      </div>
    </form>
  );
}
