"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import CourseForm from "@/components/CourseForm";
import RemoveCourseDialog from "@/components/RemoveCourseDialog";
import { useAuth } from "@/components/AuthProvider";
import EventForm from "@/components/EventForm";
import { ArrowLeft, BookOpenCheck, Clock, FileText, Mail, MapPin, Pencil, Plus, School, Trash2, Upload, User } from "lucide-react";
import { DateTile, ErrorBox, Modal, TypeBadge } from "@/components/ui";
import { api, fmtTime, pct, providerName, type CalEvent, type Course, type GradeItem, type Syllabus } from "@/lib/api";

const STUDY_TYPES = ["exam", "quiz"];

/** Grade breakdown from the syllabus; if it had none, add up the weights on individual items. */
function breakdown(course: Course, events: CalEvent[]): { items: GradeItem[]; fromItems: boolean } {
  if (course.grading.length) return { items: course.grading, fromItems: false };
  const sums: Record<string, number> = {};
  for (const e of events) {
    const n = e.weight ? pct(e.weight) : null;
    if (n !== null && n <= 100) sums[e.type] = (sums[e.type] ?? 0) + n;
  }
  const items = Object.entries(sums).map(([t, n]) => ({ category: t[0].toUpperCase() + t.slice(1) + (t.endsWith("s") ? "" : "s"), weight: `${+n.toFixed(1)}%` }));
  return { items, fromItems: true };
}

const STATUS: Record<string, [string, string]> = {
  uploaded: ["Uploaded", "bg-rule-soft text-ink-soft"],
  processing: ["Reading", "bg-brand-50 text-brand-700"],
  review: ["Needs review", "bg-hi-soft text-[#7A6300]"],
  confirmed: ["Confirmed", "bg-[#E6F4EC] text-[#166B46]"],
  failed: ["Failed", "bg-redpen-soft text-[#A82A1E]"],
};

export default function CourseDetail() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [course, setCourse] = useState<Course | null>(null);
  const [syllabi, setSyllabi] = useState<Syllabus[]>([]);
  const [events, setEvents] = useState<CalEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [removing, setRemoving] = useState(false);
  const { user } = useAuth();
  const [editEvent, setEditEvent] = useState<CalEvent | null | "new">(null);

  async function load() {
    try {
      const [c, s, e] = await Promise.all([
        api<Course>(`/api/courses/${id}`),
        api<Syllabus[]>(`/api/syllabi?course_id=${id}`),
        api<CalEvent[]>(`/api/events?course_id=${id}`),
      ]);
      setCourse(c);
      setSyllabi(s);
      setEvents(e);
    } catch (err) {
      setError((err as Error).message);
    }
  }

  useEffect(() => {
    load();
  }, [id]);


  async function removeSyllabus(s: Syllabus) {
    if (!window.confirm(`Delete ${s.filename} and the deadlines extracted from it?`)) return;
    await api(`/api/syllabi/${s.id}`, { method: "DELETE" });
    load();
  }

  if (!course) {
    return (
      <AppShell>
        <ErrorBox message={error} />
        {!error && <p className="muted">Loading…</p>}
      </AppShell>
    );
  }

  const info = (
    [
      [User, "Instructor", course.instructor, null],
      [Mail, "Email", course.instructor_email, course.instructor_email ? `mailto:${course.instructor_email}` : null],
      [MapPin, "Room", course.location, null],
      [Clock, "Class meets", course.meeting_times, null],
      [Clock, "Office hours", course.office_hours ? `Office hours: ${course.office_hours}` : "", null],
      [School, "School", course.school, null],
    ] as const
  ).filter(([, , v]) => v);
  const grade = breakdown(course, events);

  return (
    <AppShell>
      <Link href="/courses" className="inline-flex items-center gap-1.5 text-sm font-medium text-ink-soft hover:text-ink">
        <ArrowLeft className="h-4 w-4" /> All courses
      </Link>
      <div className="mt-4 flex flex-wrap items-end justify-between gap-4">
        <div className="flex items-stretch gap-4">
          <span className="w-2 rounded-full" style={{ background: course.color }} />
          <div>
            <h1 className="h1 text-5xl">{course.code}</h1>
            <p className="mt-1.5 text-lg text-ink">{course.name || "Untitled course"}</p>
            {(course.school || course.semester) && (
              <p className="muted mt-0.5">{[course.school, course.semester].filter(Boolean).join(", ")}</p>
            )}
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link href={`/upload?course=${course.id}`} className="btn-primary">
            <Upload className="h-4 w-4" /> Upload syllabus
          </Link>
          <button className="btn-secondary" onClick={() => setEditing(true)}>
            <Pencil className="h-4 w-4" /> Edit
          </button>
          <button className="btn-ghost text-redpen hover:bg-redpen-soft hover:text-redpen" onClick={() => setRemoving(true)}>
            <Trash2 className="h-4 w-4" /> Remove
          </button>
        </div>
      </div>

      <div className="mt-10 grid gap-6 lg:grid-cols-[1fr_20rem]">
        <section className="card p-0">
          <div className="flex items-center justify-between px-5 pb-2 pt-5">
            <h2 className="h2">
              Deadlines <span className="tabular font-medium text-ink-faint">{events.length}</span>
            </h2>
            <button className="btn-secondary py-1.5" onClick={() => setEditEvent("new")}>
              <Plus className="h-4 w-4" /> Add
            </button>
          </div>
          {events.length === 0 ? (
            <p className="muted px-5 pb-6 pt-2">No deadlines yet. Upload the syllabus and they&apos;ll show up here.</p>
          ) : (
            <ul className="px-2 pb-2">
              {events.map((e) => (
                <li key={e.id} className="flex items-center gap-1">
                  <button className="flex min-w-0 flex-1 items-center gap-4 rounded-lg px-3 py-2 text-left hover:bg-paper" onClick={() => setEditEvent(e)}>
                    <DateTile date={e.due_date} tone={e.completed ? "muted" : "default"} />
                    <span className="min-w-0 flex-1">
                      <span className={`block truncate font-semibold ${e.completed ? "text-ink-faint line-through" : ""}`}>{e.title}</span>
                      <span className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-ink-soft">
                        {e.due_time && <span>{fmtTime(e.due_time)}</span>}
                        {e.weight && <span>{e.weight}</span>}
                        {!e.confirmed && <span className="rounded bg-hi-soft px-1.5 font-semibold text-[#7A6300]">Not reviewed</span>}
                      </span>
                    </span>
                    <TypeBadge type={e.type} />
                  </button>
                  {STUDY_TYPES.includes(e.type) && (
                    <Link
                      href={`/study/${e.id}`}
                      title={e.has_study_sheet ? "Open study sheet" : "Make a study sheet"}
                      aria-label={`Study sheet for ${e.title}`}
                      className={`shrink-0 rounded-md p-2 transition-colors hover:bg-paper ${e.has_study_sheet ? "text-brand-600" : "text-ink-faint hover:text-ink"}`}
                    >
                      <BookOpenCheck className="h-4 w-4" />
                    </Link>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>

        <div className="space-y-6">
        <section className="card">
          <h2 className="h2 mb-3">Course info</h2>
          {info.length === 0 && !course.description ? (
            <p className="muted">
              Nothing yet. It fills in from the syllabus, or{" "}
              <button className="link" onClick={() => setEditing(true)}>
                add it yourself
              </button>
              .
            </p>
          ) : (
            <>
              <dl className="space-y-2.5 text-sm">
                {info.map(([Icon, label, value, href]) => (
                  <div key={label} className="flex gap-2.5">
                    <Icon className="mt-0.5 h-4 w-4 shrink-0 text-ink-faint" aria-hidden />
                    <dt className="sr-only">{label}</dt>
                    <dd className="min-w-0 break-words">
                      {href ? (
                        <a href={href} className="link font-medium">
                          {value}
                        </a>
                      ) : (
                        value
                      )}
                    </dd>
                  </div>
                ))}
              </dl>
              {course.description && <p className="mt-3 border-t border-rule-soft pt-3 text-sm leading-relaxed text-ink-soft">{course.description}</p>}
            </>
          )}
        </section>

        {grade.items.length > 0 && (
          <section className="card">
            <h2 className="h2">Grade breakdown</h2>
            {grade.fromItems && <p className="muted mt-0.5">Added up from the weights on each deadline.</p>}
            <ul className="mt-3 space-y-2.5">
              {grade.items.map((g) => {
                const n = pct(g.weight);
                return (
                  <li key={g.category}>
                    <div className="flex justify-between text-sm">
                      <span>{g.category}</span>
                      <b className="tabular">{g.weight}</b>
                    </div>
                    {n !== null && n <= 100 && (
                      <div className="mt-1 h-1.5 rounded-full bg-rule-soft">
                        <div className="h-1.5 rounded-full" style={{ width: `${n}%`, background: course.color }} />
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          </section>
        )}

        <section className="card h-fit">
          <h2 className="h2 mb-3">Syllabi</h2>
          {syllabi.length === 0 ? (
            <p className="muted">None uploaded yet.</p>
          ) : (
            <ul className="space-y-3">
              {syllabi.map((s) => (
                <li key={s.id} className="rounded-xl border border-rule p-3">
                  <div className="flex items-center gap-2 text-sm font-semibold">
                    <FileText className="h-4 w-4 shrink-0 text-ink-faint" />
                    <span className="truncate">{s.filename}</span>
                  </div>
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
                    <span className={`rounded-md px-1.5 py-0.5 font-semibold ${STATUS[s.status]?.[1]}`}>{STATUS[s.status]?.[0] ?? s.status}</span>
                    <span className="text-ink-soft">{s.event_count} items</span>
                    {s.method && <span className="text-ink-faint">via {s.method === "rules" ? "rules" : providerName(s.method)}</span>}
                  </div>
                  {s.summary && <p className="mt-2 text-xs leading-relaxed text-ink-soft">{s.summary}</p>}
                  <div className="mt-3 flex gap-4 text-xs">
                    <Link href={`/review/${s.id}`} className="link">
                      {s.status === "review" ? "Review" : "Open"}
                    </Link>
                    <button className="font-semibold text-redpen hover:underline" onClick={() => removeSyllabus(s)}>
                      Delete
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
        </div>
      </div>

      <RemoveCourseDialog
        course={removing ? course : null}
        googleConnected={user?.google_connected}
        onClose={() => setRemoving(false)}
        onRemoved={() => router.push("/courses")}
      />
      <Modal open={editing} onClose={() => setEditing(false)} title="Edit course">
        <CourseForm
          course={course}
          onCancel={() => setEditing(false)}
          onSaved={() => {
            setEditing(false);
            load();
          }}
        />
      </Modal>
      <Modal open={editEvent !== null} onClose={() => setEditEvent(null)} title={editEvent === "new" ? "Add deadline" : "Edit deadline"}>
        {editEvent !== null && (
          <EventForm
            courses={[course]}
            event={editEvent === "new" ? null : editEvent}
            defaultCourseId={course.id}
            onCancel={() => setEditEvent(null)}
            onSaved={() => {
              setEditEvent(null);
              load();
            }}
            onDeleted={() => {
              setEditEvent(null);
              load();
            }}
          />
        )}
      </Modal>
    </AppShell>
  );
}
