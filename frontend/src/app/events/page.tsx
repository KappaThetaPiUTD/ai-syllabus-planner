"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import AppShell from "@/components/AppShell";
import { buddy } from "@/components/Buddy";
import { askTime } from "@/components/TimePrompt";
import EventForm from "@/components/EventForm";
import Link from "next/link";
import { ArrowLeft, Check, Link2, ListChecks, Plus, Search } from "lucide-react";
import { CourseChip, DateTile, Empty, ErrorBox, Modal, PageHeader, TypeBadge } from "@/components/ui";
import { api, daysUntil, EVENT_TYPES, fmtDate, fmtTime, initialQuery, relativeDay, type CalEvent, type Course } from "@/lib/api";

const SHOWS = ["upcoming", "overdue", "past", "done", "all"] as const;
type Show = (typeof SHOWS)[number];

export default function EventsPage() {
  const [events, setEvents] = useState<CalEvent[]>([]);
  const [courses, setCourses] = useState<Course[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [course, setCourse] = useState<string>("");
  const [type, setType] = useState<string>("");
  const [show, setShow] = useState<Show>("upcoming");
  const [q, setQ] = useState("");
  const [edit, setEdit] = useState<CalEvent | null | "new">(null);
  const [earlier, setEarlier] = useState<CalEvent[]>([]); // due before the student added them

  async function load() {
    try {
      const [all, c] = await Promise.all([api<CalEvent[]>("/api/events?confirmed=true"), api<Course[]>("/api/courses")]);
      setEvents(all.filter((e) => e.listing === "deadline"));
      setEarlier(all.filter((e) => e.listing === "earlier" && !e.completed));
      setCourses(c);
    } catch (err) {
      setError((err as Error).message);
    }
  }
  useEffect(() => {
    load();
    // Filters can come from a link, e.g. /events?type=exam or /events?show=overdue
    const p = initialQuery();
    const sh = p.get("show") as Show | null;
    if (sh && SHOWS.includes(sh)) setShow(sh);
    if (p.get("type")) setType(p.get("type")!);
    if (p.get("course")) setCourse(p.get("course")!);
    openId.current = p.get("open");
  }, []);

  // /events?open=12 (from the dashboard) opens that deadline's editor once the list has loaded.
  const openId = useRef<string | null>(null);
  useEffect(() => {
    if (!openId.current || !events.length) return;
    const target = events.find((e) => String(e.id) === openId.current);
    openId.current = null;
    if (target) setEdit(target);
  }, [events]);

  // Keep the URL in step so a filtered view can be bookmarked or shared.
  useEffect(() => {
    const p = new URLSearchParams();
    if (show !== "upcoming") p.set("show", show);
    if (type) p.set("type", type);
    if (course) p.set("course", course);
    const qs = p.toString();
    window.history.replaceState(null, "", qs ? `/events?${qs}` : "/events");
  }, [show, type, course]);

  const filtered = useMemo(
    () =>
      events.filter(
        (e) =>
          (!course || e.course_id === Number(course)) &&
          (!type || e.type === type) &&
          matchesShow(e, show) &&
          (!q || `${e.title} ${e.description}`.toLowerCase().includes(q.toLowerCase())),
      ),
    [events, course, type, show, q],
  );

  function matchesShow(e: CalEvent, s: Show) {
    const n = daysUntil(e.due_date);
    if (s === "upcoming") return !e.completed && n >= 0;
    if (s === "overdue") return !e.completed && n < 0;
    if (s === "past") return n < 0;
    if (s === "done") return e.completed;
    return true;
  }
  const counts = Object.fromEntries(SHOWS.map((k) => [k, events.filter((e) => matchesShow(e, k)).length])) as Record<Show, number>;

  async function toggle(e: CalEvent) {
    if (!e.completed) {
      buddy("done");
      askTime(e);
    }
    setEvents((list) => list.map((x) => (x.id === e.id ? { ...x, completed: !x.completed } : x)));
    await api(`/api/events/${e.id}`, { method: "PATCH", json: { completed: !e.completed } });
  }

  // Group by month for readability
  // Past and done read best newest-first.
  const ordered = show === "past" || show === "done" ? [...filtered].reverse() : filtered;
  const groups = ordered.reduce<Record<string, CalEvent[]>>((acc, e) => {
    const k = fmtDate(e.due_date, { month: "long", year: "numeric" });
    (acc[k] ||= []).push(e);
    return acc;
  }, {});

  return (
    <AppShell>
      <Link href="/dashboard" className="mb-4 inline-flex items-center gap-1.5 text-sm font-medium text-ink-soft hover:text-ink">
        <ArrowLeft className="h-4 w-4" /> Dashboard
      </Link>
      <PageHeader title="Deadlines" sub="Everything you've confirmed, from every class. Click one to edit it.">
        <button className="btn-primary" disabled={!courses.length} onClick={() => setEdit("new")}>
          <Plus className="h-4 w-4" /> Add deadline
        </button>
      </PageHeader>
      <ErrorBox message={error} />

      <div className="mb-6 flex flex-wrap items-center gap-2">
        <div className="relative w-full sm:w-64">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-faint" />
          <input className="input pl-9" placeholder="Search deadlines" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search deadlines" />
        </div>
        <select className="input w-auto" value={course} onChange={(e) => setCourse(e.target.value)} aria-label="Course">
          <option value="">All courses</option>
          {courses.map((c) => (
            <option key={c.id} value={c.id}>
              {c.code}
            </option>
          ))}
        </select>
        <select className="input w-auto capitalize" value={type} onChange={(e) => setType(e.target.value)} aria-label="Type">
          <option value="">All types</option>
          {EVENT_TYPES.map((t) => (
            <option key={t}>{t}</option>
          ))}
        </select>
        <div className="seg sm:ml-auto">
          {SHOWS.map((s) => (
            <button key={s} aria-pressed={show === s} onClick={() => setShow(s)} className={s === "overdue" && counts.overdue ? "!text-redpen" : ""}>
              {s} <span className="tabular text-ink-faint">{counts[s]}</span>
            </button>
          ))}
        </div>
      </div>

      <EarlierItems items={earlier} onChange={load} />

      {filtered.length === 0 ? (
        <Empty title="No deadlines match" icon={ListChecks}>
          Try a different filter, or upload a syllabus.
        </Empty>
      ) : (
        <div className="space-y-8">
          {Object.entries(groups).map(([month, list]) => (
            <section key={month}>
              <h2 className="mb-3 font-display text-2xl font-extrabold">{month}</h2>
              <ul className="card divide-y divide-rule-soft p-0">
                {list.map((e) => {
                  const n = daysUntil(e.due_date);
                  const overdue = !e.completed && n < 0;
                  const soon = !e.completed && n >= 0 && n <= 2;
                  return (
                    <li key={e.id} className="flex items-center gap-3 px-3 py-2 first:rounded-t-2xl last:rounded-b-2xl hover:bg-paper sm:px-4">
                      <button className="flex min-w-0 flex-1 items-center gap-4 text-left" onClick={() => setEdit(e)}>
                        <DateTile date={e.due_date} tone={e.completed ? "muted" : overdue || soon ? "urgent" : "default"} />
                        <span className="min-w-0 flex-1">
                          <span className={`block truncate font-semibold ${e.completed ? "text-ink-faint line-through" : ""}`}>{e.title}</span>
                          <span className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink-soft">
                            <CourseChip code={e.course_code} color={e.course_color} />
                            <TypeBadge type={e.type} />
                            {e.due_time && <span>{fmtTime(e.due_time)}</span>}
                            {e.weight && <span>{e.weight}</span>}
                            {e.google_event_id && (
                              <span className="inline-flex items-center gap-1 text-ink-faint" title="On Google Calendar">
                                <Link2 className="h-3 w-3" /> Synced
                              </span>
                            )}
                          </span>
                        </span>
                        <span className={`hidden w-24 text-right text-sm sm:block ${overdue || soon ? "font-bold text-redpen" : "text-ink-soft"}`}>
                          {relativeDay(e.due_date)}
                        </span>
                      </button>
                      <button
                        onClick={() => toggle(e)}
                        aria-pressed={e.completed}
                        aria-label={e.completed ? `Mark ${e.title} not done` : `Mark ${e.title} done`}
                        title={e.completed ? "Mark not done" : "Mark done"}
                        className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full border-2 transition-colors ${
                          e.completed ? "border-ink bg-ink text-hi" : "border-rule text-transparent hover:border-ink-soft hover:text-ink-faint"
                        }`}
                      >
                        <Check className="h-4 w-4" strokeWidth={3} />
                      </button>
                    </li>
                  );
                })}
              </ul>
            </section>
          ))}
        </div>
      )}

      <Modal open={edit !== null} onClose={() => setEdit(null)} title={edit === "new" ? "Add deadline" : "Edit deadline"}>
        {edit !== null && (
          <EventForm
            courses={courses}
            event={edit === "new" ? null : edit}
            onCancel={() => setEdit(null)}
            onSaved={() => {
              setEdit(null);
              load();
            }}
            onDeleted={() => {
              setEdit(null);
              load();
            }}
          />
        )}
      </Modal>
    </AppShell>
  );
}

/** Work that was due before the student added the syllabus or Canvas. It sits on the calendar only,
 *  so it doesn't all show as overdue. Anything not turned in yet can be moved to the deadlines. */
function EarlierItems({ items, onChange }: { items: CalEvent[]; onChange: () => void }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState<number | null>(null);
  if (!items.length) return null;
  async function set(e: CalEvent, json: Partial<CalEvent>) {
    setBusy(e.id);
    try {
      await api(`/api/events/${e.id}`, { method: "PATCH", json });
      onChange();
    } finally {
      setBusy(null);
    }
  }
  return (
    <section className="mb-6 rounded-xl border border-rule bg-paper px-4 py-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <p className="flex-1 text-sm">
          <b>{items.length}</b> {items.length === 1 ? "thing was" : "things were"} due before you added {items.length === 1 ? "it" : "them"}.
          They&apos;re on your calendar only. Haven&apos;t turned one in? Add it here and it shows as overdue.
        </p>
        <button className="btn-secondary py-1.5" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
          {open ? "Hide" : "Show them"}
        </button>
      </div>
      {open && (
        <ul className="mt-3 divide-y divide-rule-soft rounded-lg border border-rule bg-white">
          {items.map((e) => (
            <li key={e.id} className="flex flex-wrap items-center gap-x-3 gap-y-2 px-3 py-2">
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-semibold">{e.title}</span>
                <span className="mt-0.5 flex items-center gap-3 text-xs text-ink-soft">
                  <CourseChip code={e.course_code} color={e.course_color} />
                  {fmtDate(e.due_date)}
                </span>
              </span>
              <button className="btn-ghost py-1 text-sm" disabled={busy === e.id} onClick={() => set(e, { completed: true })}>
                Turned in
              </button>
              <button className="btn-primary py-1 text-sm" disabled={busy === e.id} onClick={() => set(e, { listing: "deadline" })}>
                Still to do
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
