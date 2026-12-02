"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import AppShell from "@/components/AppShell";
import EventForm from "@/components/EventForm";
import { ArrowLeft, CalendarCheck, ChevronLeft, ChevronRight } from "lucide-react";
import { ErrorBox, Modal, TYPE_STYLES } from "@/components/ui";
import { api, initialQuery, toISODate, type CalEvent, type Course } from "@/lib/api";

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export default function CalendarPage() {
  const [month, setMonth] = useState(() => {
    const d = new Date();
    return new Date(d.getFullYear(), d.getMonth(), 1);
  });
  const [events, setEvents] = useState<CalEvent[]>([]);
  const [courses, setCourses] = useState<Course[]>([]);
  const [hidden, setHidden] = useState<Set<number>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const [edit, setEdit] = useState<{ event: CalEvent | null; date?: string } | null>(null);
  const [focus, setFocus] = useState<string | null>(null); // day picked on the dashboard

  async function load(first = false) {
    try {
      const [e, c] = await Promise.all([api<CalEvent[]>("/api/events?confirmed=true"), api<Course[]>("/api/courses")]);
      setEvents(e);
      setCourses(c);
      // Coming from the dashboard: /calendar?d=2026-12-04&open=12 shows that day (and opens that item).
      const p = first ? initialQuery() : null;
      const d = p?.get("d");
      if (d && /^\d{4}-\d{2}-\d{2}$/.test(d)) {
        const [y, m] = d.split("-").map(Number);
        setMonth(new Date(y, m - 1, 1));
        setFocus(d);
        const target = e.find((x) => String(x.id) === p?.get("open"));
        if (target) setEdit({ event: target });
        window.history.replaceState(null, "", "/calendar");
        return;
      }
      // Jump to the first month with deadlines if the current month is empty
      if (e.length && !e.some((x) => x.due_date.slice(0, 7) === toISODate(month).slice(0, 7))) {
        const today = toISODate(new Date());
        const next = e.find((x) => x.due_date >= today) ?? e[0];
        const [y, m] = next.due_date.split("-").map(Number);
        setMonth(new Date(y, m - 1, 1));
      }
    } catch (err) {
      setError((err as Error).message);
    }
  }
  useEffect(() => {
    load(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const days = useMemo(() => {
    const start = new Date(month);
    start.setDate(1 - ((month.getDay() + 6) % 7)); // back up to Monday
    return Array.from({ length: 42 }, (_, i) => {
      const d = new Date(start);
      d.setDate(start.getDate() + i);
      return d;
    });
  }, [month]);

  const byDay = useMemo(() => {
    const m: Record<string, CalEvent[]> = {};
    for (const e of events) if (!hidden.has(e.course_id)) (m[e.due_date] ||= []).push(e);
    return m;
  }, [events, hidden]);

  const todayStr = toISODate(new Date());
  const shift = (n: number) => setMonth((m) => new Date(m.getFullYear(), m.getMonth() + n, 1));

  return (
    <AppShell>
      <Link href="/dashboard" className="mb-4 inline-flex items-center gap-1.5 text-sm font-medium text-ink-soft hover:text-ink">
        <ArrowLeft className="h-4 w-4" /> Dashboard
      </Link>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <h1 className="h1">
          {month.toLocaleDateString(undefined, { month: "long" })} <span className="text-ink-faint">{month.getFullYear()}</span>
        </h1>
        <div className="flex flex-wrap gap-2">
          <div className="flex rounded-lg border border-rule bg-white">
            <button className="btn-ghost rounded-r-none px-2.5" onClick={() => shift(-1)} aria-label="Previous month">
              <ChevronLeft className="h-4 w-4" />
            </button>
            <button
              className="btn-ghost rounded-none border-x border-rule"
              onClick={() => {
                const d = new Date();
                setMonth(new Date(d.getFullYear(), d.getMonth(), 1));
              }}
            >
              Today
            </button>
            <button className="btn-ghost rounded-l-none px-2.5" onClick={() => shift(1)} aria-label="Next month">
              <ChevronRight className="h-4 w-4" />
            </button>
          </div>
          <Link href="/settings" className="btn-primary">
            <CalendarCheck className="h-4 w-4" /> Sync calendars
          </Link>
        </div>
      </div>
      <ErrorBox message={error} />

      {courses.length > 0 && (
        <div className="mb-4 flex flex-wrap gap-2" aria-label="Show or hide courses">
          {courses.map((c) => {
            const off = hidden.has(c.id);
            return (
              <button
                key={c.id}
                aria-pressed={!off}
                onClick={() =>
                  setHidden((h) => {
                    const n = new Set(h);
                    if (n.has(c.id)) n.delete(c.id);
                    else n.add(c.id);
                    return n;
                  })
                }
                className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-bold transition ${
                  off ? "border-rule text-ink-faint line-through" : "border-rule bg-white text-ink hover:border-ink-faint"
                }`}
              >
                <span className="h-2.5 w-2.5 rounded-[3px]" style={{ background: off ? "#DDE1EA" : c.color }} />
                {c.code}
              </button>
            );
          })}
        </div>
      )}

      <div className="overflow-x-auto rounded-xl border border-rule bg-white">
        <div className="min-w-[720px]">
          <div className="grid grid-cols-7 border-b border-rule">
            {WEEKDAYS.map((d) => (
              <div key={d} className="px-3 py-2 text-xs font-bold text-ink-soft">
                {d}
              </div>
            ))}
          </div>
          <div className="grid grid-cols-7">
            {days.map((d, idx) => {
              const key = toISODate(d);
              const inMonth = d.getMonth() === month.getMonth();
              const list = byDay[key] ?? [];
              const isToday = key === todayStr;
              const weekend = idx % 7 >= 5;
              return (
                <div
                  key={key}
                  onDoubleClick={() => courses.length && setEdit({ event: null, date: key })}
                  className={`min-h-[118px] border-b border-r border-rule-soft p-1.5 [&:nth-child(7n)]:border-r-0 ${
                    key === focus ? "bg-brand-50 ring-2 ring-inset ring-brand-500" : !inMonth ? "bg-paper/70" : weekend ? "bg-paper/30" : ""
                  }`}
                >
                  <div
                    className={`mb-1 flex h-7 w-7 items-center justify-center rounded-full font-display text-base font-bold ${
                      isToday ? "bg-hi text-ink" : inMonth ? "text-ink" : "text-ink-faint/60"
                    }`}
                  >
                    {d.getDate()}
                  </div>
                  <div className="space-y-1">
                    {list.slice(0, 4).map((e) => {
                      const t = TYPE_STYLES[e.type] ?? TYPE_STYLES.other;
                      const offList = e.listing !== "deadline"; // calendar only: a school date, or due before it was added
                      return (
                        <button
                          key={e.id}
                          onClick={() => setEdit({ event: e })}
                          title={`${e.course_code}: ${e.title} (${offList ? "calendar only" : e.type})`}
                          className={`flex w-full items-center gap-1 truncate rounded-md px-1.5 py-0.5 text-left text-[11px] font-semibold ${
                            offList ? "border border-dashed border-rule bg-white text-ink-soft" : `${t.bg} ${t.text}`
                          } ${e.completed ? "line-through opacity-50" : ""} hover:brightness-95`}
                        >
                          <span className="h-3 w-[3px] shrink-0 rounded-full" style={{ background: e.course_color }} />
                          <span className="truncate">
                            <span className="opacity-70">{e.course_code}</span> {e.title}
                          </span>
                        </button>
                      );
                    })}
                    {list.length > 4 && <div className="px-1.5 text-[11px] font-semibold text-ink-soft">+{list.length - 4} more</div>}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>

      <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-x-4 gap-y-2 text-xs text-ink-soft">
          {Object.entries(TYPE_STYLES).map(([t, s]) => (
            <span key={t} className="inline-flex items-center gap-1.5 capitalize">
              <span className="h-2.5 w-2.5 rounded-sm" style={{ background: s.hex }} />
              {t}
            </span>
          ))}
        </div>
        <p className="text-xs text-ink-faint">
          <span className="mr-1 inline-block h-2.5 w-4 -translate-y-px rounded-sm border border-dashed border-ink-faint align-middle" /> Calendar only (not in
          your deadlines). Double-click a day to add a deadline.
        </p>
      </div>

      <Modal open={edit !== null} onClose={() => setEdit(null)} title={!edit?.event ? "Add deadline" : edit.event.listing === "deadline" ? "Edit deadline" : "Calendar date"}>
        {edit && (
          <EventForm
            courses={courses}
            event={edit.event}
            defaultDate={edit.date}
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
