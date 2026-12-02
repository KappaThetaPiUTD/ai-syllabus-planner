"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { ArrowRight, BookOpenCheck, Check, ScanSearch, Upload } from "lucide-react";
import AppShell from "@/components/AppShell";
import { buddy } from "@/components/Buddy";
import { useAuth } from "@/components/AuthProvider";
import { CourseChip, DateTile, Empty, ErrorBox, PageHeader, TYPE_STYLES, TypeBadge } from "@/components/ui";
import { api, daysUntil, fmtDate, fmtTime, relativeDay, toISODate, type CalEvent, type Course, type Health, type Stats } from "@/lib/api";

function mondayOf(d: Date) {
  const m = new Date(d);
  m.setHours(0, 0, 0, 0);
  m.setDate(m.getDate() - ((m.getDay() + 6) % 7));
  return m;
}

function DoneButton({ e, onToggle }: { e: CalEvent; onToggle: (e: CalEvent) => void }) {
  return (
    <button
      onClick={() => onToggle(e)}
      aria-pressed={e.completed}
      aria-label={e.completed ? `Mark ${e.title} not done` : `Mark ${e.title} done`}
      title={e.completed ? "Mark not done" : "Mark done"}
      className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full border-2 transition-colors ${
        e.completed ? "border-ink bg-ink text-hi" : "border-rule text-transparent hover:border-ink-soft hover:text-ink-faint"
      }`}
    >
      <Check className="h-4 w-4" strokeWidth={3} />
    </button>
  );
}

function Row({ e, onToggle }: { e: CalEvent; onToggle: (e: CalEvent) => void }) {
  const n = daysUntil(e.due_date);
  const urgent = !e.completed && n <= 2;
  return (
    <li className="flex items-center gap-2 rounded-lg pr-3 hover:bg-paper">
      <Link href={`/events?open=${e.id}`} className="flex min-w-0 flex-1 items-center gap-4 py-2.5 pl-3" title="Open in Deadlines">
      <DateTile date={e.due_date} tone={e.completed ? "muted" : urgent ? "urgent" : "default"} />
      <div className="min-w-0 flex-1">
        <div className={`truncate font-semibold ${e.completed ? "text-ink-faint line-through" : ""}`}>{e.title}</div>
        <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
          <CourseChip code={e.course_code} color={e.course_color} />
          <TypeBadge type={e.type} />
          {e.due_time && <span className="text-xs text-ink-soft">{fmtTime(e.due_time)}</span>}
          {e.weight && <span className="text-xs text-ink-soft">{e.weight}</span>}
        </div>
      </div>
      <span className={`hidden whitespace-nowrap text-sm sm:block ${urgent ? "font-bold text-redpen" : "text-ink-soft"}`}>{relativeDay(e.due_date)}</span>
      </Link>
      <DoneButton e={e} onToggle={onToggle} />
    </li>
  );
}

export default function Dashboard() {
  const { user } = useAuth();
  const [stats, setStats] = useState<Stats | null>(null);
  const [events, setEvents] = useState<CalEvent[] | null>(null);
  const [courses, setCourses] = useState<Course[]>([]);
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    try {
      const [s, ev, cs, h] = await Promise.all([
        api<Stats>("/api/events/stats"),
        api<CalEvent[]>("/api/events?confirmed=true"),
        api<Course[]>("/api/courses"),
        api<Health>("/api/health"),
      ]);
      setStats(s);
      setEvents(ev);
      setCourses(cs);
      setHealth(h);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function toggle(e: CalEvent) {
    setEvents((list) => list?.map((x) => (x.id === e.id ? { ...x, completed: !x.completed } : x)) ?? null);
    if (!e.completed) buddy("done");
    try {
      await api(`/api/events/${e.id}`, { method: "PATCH", json: { completed: !e.completed } });
      api<Stats>("/api/events/stats").then(setStats);
    } catch (err) {
      setError((err as Error).message);
      load();
    }
  }

  const today = toISODate(new Date());
  const monday = mondayOf(new Date());
  const week = useMemo(
    () =>
      Array.from({ length: 7 }, (_, i) => {
        const d = new Date(monday);
        d.setDate(monday.getDate() + i);
        return d;
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [monday.getTime()],
  );
  const weekStart = toISODate(week[0]);
  const weekEnd = toISODate(week[6]);

  const all = events ?? [];
  const overdue = all.filter((e) => !e.completed && e.due_date < today);
  const byDay = all.reduce<Record<string, CalEvent[]>>((m, e) => {
    if (e.due_date >= weekStart && e.due_date <= weekEnd) (m[e.due_date] ||= []).push(e);
    return m;
  }, {});
  const later = all.filter((e) => !e.completed && e.due_date > weekEnd).slice(0, 6);
  const exams = all.filter((e) => (e.type === "exam" || e.type === "quiz") && !e.completed && e.due_date >= today);
  const nextExam = exams.find((e) => e.type === "exam") ?? exams[0];
  const weekCount = Object.values(byDay).flat().filter((e) => !e.completed).length;
  const weekExams = Object.values(byDay).flat().filter((e) => e.type === "exam" && !e.completed).length;

  const maxLoad = Math.max(1, ...(stats?.weeks.map((w) => w.load) ?? [1]));
  const first = user?.name?.split(" ")[0];
  const todayLabel = new Date().toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });

  const summary =
    events === null
      ? " "
      : weekCount === 0
        ? "Nothing due this week."
        : `${weekCount} thing${weekCount === 1 ? "" : "s"} due this week${weekExams ? `, including ${weekExams} exam${weekExams === 1 ? "" : "s"}` : ""}.`;

  return (
    <AppShell>
      <PageHeader
        title={first ? `Hi, ${first}` : "Your semester"}
        sub={
          <>
            {todayLabel}.{" "}
            {weekCount > 0 ? (
              <Link href="/events" className="underline decoration-rule underline-offset-4 hover:text-ink hover:decoration-ink">
                {summary}
              </Link>
            ) : (
              summary
            )}
          </>
        }
      >
        <Link href="/upload" className="btn-primary">
          <Upload className="h-4 w-4" /> Upload syllabus
        </Link>
      </PageHeader>

      <div className="space-y-3 empty:hidden">
        <ErrorBox message={error} />
        {health && !health.ai_enabled && (
          <div className="rounded-lg border border-hi-deep/40 bg-hi-soft px-4 py-3 text-sm text-[#5C4A00]">
            AI extraction is off, so the built-in rule-based parser is used. To turn AI on, add a free <code className="font-semibold">GEMINI_API_KEY</code>{" "}
            from aistudio.google.com to the backend and restart it.
          </div>
        )}
        {stats?.needs_review && (
          <Link href="/upload" className="group flex items-center gap-3 rounded-lg border border-brand-200 bg-brand-50 px-4 py-3 text-sm font-semibold text-brand-800">
            <ScanSearch className="h-5 w-5 shrink-0" />
            <span className="flex-1">A syllabus is ready for you to check.</span>
            <span className="inline-flex items-center gap-1">
              Review it <ArrowRight className="h-4 w-4 transition-transform group-hover:translate-x-0.5" />
            </span>
          </Link>
        )}
      </div>

      {/* This week, laid out like a planner spread */}
      <section className="mt-6 overflow-hidden rounded-xl border border-rule bg-white" aria-label="This week">
        <div className="flex items-center justify-between border-b border-rule-soft px-4 py-2.5">
          <Link href="/calendar" className="h2 hover:underline">
            This week
          </Link>
          <Link href="/calendar" className="link inline-flex items-center gap-1 text-sm">
            Open calendar <ArrowRight className="h-4 w-4" />
          </Link>
        </div>
        <div className="overflow-x-auto">
        <div className="grid min-w-[760px] grid-cols-7 divide-x divide-rule-soft">
          {week.map((d) => {
            const key = toISODate(d);
            const isToday = key === today;
            const past = key < today;
            const list = byDay[key] ?? [];
            return (
              <div key={key} className={`group relative min-h-[9.5rem] p-2.5 transition-colors hover:bg-paper ${past ? "bg-paper/50" : ""}`}>
                {/* the whole day opens the calendar; items sit above this link */}
                <Link href={`/calendar?d=${key}`} className="absolute inset-0" aria-label={`Open ${d.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" })} in the calendar`} />
                <div className="pointer-events-none relative mb-2 flex items-baseline gap-1.5 px-0.5">
                  <span className={`text-xs font-bold ${isToday ? "text-ink" : "text-ink-soft"}`}>{d.toLocaleDateString(undefined, { weekday: "short" })}</span>
                  <span className={`font-display text-2xl font-extrabold leading-none ${isToday ? "rounded-md bg-hi px-1.5 py-0.5 text-ink" : past ? "text-ink-faint" : "text-ink"}`}>
                    {d.getDate()}
                  </span>
                </div>
                <ul className="relative space-y-1">
                  {list.map((e) => {
                    const t = TYPE_STYLES[e.type] ?? TYPE_STYLES.other;
                    return (
                      <li key={e.id}>
                        <Link
                          href={`/calendar?d=${e.due_date}&open=${e.id}`}
                          title={`${e.course_code}: ${e.title}`}
                          className={`block w-full rounded-md px-2 py-1 text-left text-xs leading-snug ${t.bg} ${t.text} ${e.completed ? "line-through opacity-45" : "hover:brightness-95"}`}
                        >
                          <span className="block font-bold">{e.course_code}</span>
                          <span className="line-clamp-2">{e.title}</span>
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </div>
            );
          })}
        </div>
        </div>
      </section>

      <div className="mt-6 grid gap-6 lg:grid-cols-[1fr_19rem]">
        <div className="space-y-6">
          {overdue.length > 0 && (
            <section className="rounded-xl border border-redpen/30 bg-white">
              <div className="flex items-baseline justify-between px-5 pb-1 pt-4">
                <Link href="/events?show=overdue" className="h2 text-redpen hover:underline">
                  Overdue <span className="tabular font-medium">{overdue.length}</span>
                </Link>
                <span className="text-xs text-ink-soft">Check them off if they&apos;re done</span>
              </div>
              <ul className="px-2 pb-2">
                {overdue.map((e) => (
                  <Row key={e.id} e={e} onToggle={toggle} />
                ))}
              </ul>
            </section>
          )}

          <section className="card p-0">
            <div className="flex items-center justify-between px-5 pb-1 pt-4">
              <Link href="/events" className="h2 hover:underline">
                After this week
              </Link>
              <Link href="/events" className="link text-sm">
                All deadlines
              </Link>
            </div>
            {events === null ? (
              <div className="space-y-2 p-5">
                {[0, 1, 2].map((i) => (
                  <div key={i} className="h-14 animate-pulse rounded-lg bg-rule-soft" />
                ))}
              </div>
            ) : later.length === 0 ? (
              <div className="p-5">
                <Empty title="Nothing scheduled yet" icon={Check}>
                  {courses.length === 0 ? (
                    <>
                      Start by <Link href="/upload" className="link">uploading a syllabus</Link>. The course is set up for you.
                    </>
                  ) : (
                    <>
                      <Link href="/upload" className="link">Upload a syllabus</Link> to fill in the rest of your semester.
                    </>
                  )}
                </Empty>
              </div>
            ) : (
              <ul className="px-2 pb-2">
                {later.map((e) => (
                  <Row key={e.id} e={e} onToggle={toggle} />
                ))}
              </ul>
            )}
          </section>
        </div>

        <div className="space-y-6">
          {nextExam && (
            <section className="card">
              <div className="flex items-baseline justify-between">
                <h2 className="h2">Next {nextExam.type}</h2>
                <Link href="/events?type=exam" className="link text-sm">
                  All exams
                </Link>
              </div>
              <div className="mt-3 flex items-center gap-4">
                <DateTile date={nextExam.due_date} tone={daysUntil(nextExam.due_date) <= 3 ? "urgent" : "default"} />
                <div className="min-w-0">
                  <div className="truncate font-semibold">{nextExam.title}</div>
                  <div className="mt-1 flex flex-wrap items-center gap-x-3 text-xs text-ink-soft">
                    <CourseChip code={nextExam.course_code} color={nextExam.course_color} />
                    {nextExam.weight && <span>{nextExam.weight}</span>}
                    <span>{relativeDay(nextExam.due_date)}</span>
                  </div>
                </div>
              </div>
              <Link href={`/study/${nextExam.id}`} className="btn-secondary mt-4 w-full">
                <BookOpenCheck className="h-4 w-4" /> {nextExam.has_study_sheet ? "Open study sheet" : "Make a study sheet"}
              </Link>
            </section>
          )}

          <section className="card">
            <h2 className="h2">Workload by week</h2>
            <p className="muted mt-0.5">Exams and projects count extra.</p>
            {!stats || stats.weeks.length === 0 ? (
              <p className="muted mt-4">No confirmed deadlines yet.</p>
            ) : (
              <>
                <div className="mt-5 flex h-28 items-end gap-1">
                  {stats.weeks.map((w) => {
                    const now = w.week_start === weekStart;
                    const heavy = w.load / maxLoad > 0.7;
                    return (
                      <Link
                        href={`/calendar?d=${w.week_start}`}
                        key={w.week_start}
                        className="flex h-full flex-1 flex-col justify-end hover:opacity-80"
                        title={`Week of ${fmtDate(w.week_start, { month: "short", day: "numeric" })}: ${w.count} items, ${w.exams} exams`}
                      >
                        <div
                          className={`w-full rounded-t-[2px] ${now ? "bg-hi-deep" : heavy ? "bg-redpen" : "bg-ink/80"}`}
                          style={{ height: `${Math.max(6, (w.load / maxLoad) * 100)}%` }}
                        />
                      </Link>
                    );
                  })}
                </div>
                <div className="mt-2 flex justify-between text-[11px] text-ink-faint">
                  <span>{fmtDate(stats.weeks[0].week_start, { month: "short", day: "numeric" })}</span>
                  <span className="flex items-center gap-1.5">
                    <span className="h-2 w-2 rounded-sm bg-hi-deep" /> this week
                    <span className="ml-2 h-2 w-2 rounded-sm bg-redpen" /> heavy
                  </span>
                </div>
              </>
            )}
            {stats && stats.total > 0 && (
              <p className="mt-4 border-t border-rule-soft pt-3 text-sm text-ink-soft">
                <b className="tabular text-ink">{stats.completed}</b> of {stats.total} deadlines done this semester.
              </p>
            )}
          </section>

          <section className="card">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="h2">Courses</h2>
              <Link href="/courses" className="link text-sm">
                Manage
              </Link>
            </div>
            {courses.length === 0 ? (
              <p className="muted">No courses yet.</p>
            ) : (
              <ul className="-mx-2">
                {courses.map((c) => (
                  <li key={c.id}>
                    <Link href={`/courses/${c.id}`} className="flex items-center gap-3 rounded-md px-2 py-2 hover:bg-paper">
                      <span className="h-8 w-1 rounded-full" style={{ background: c.color }} />
                      <span className="min-w-0 flex-1">
                        <span className="block text-sm font-bold">{c.code}</span>
                        <span className="block truncate text-xs text-ink-soft">{c.name || "No name yet"}</span>
                      </span>
                      <span className="tabular text-xs text-ink-soft">{c.event_count}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>
    </AppShell>
  );
}
