"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Flame, Gauge } from "lucide-react";
import { api, fmtDate, toISODate, type Crunch, type Priority, type Stats } from "@/lib/api";

/** 0 = calm grey, 50 = highlighter yellow, 100 = red pen. */
export function heatColor(heat: number) {
  const stops: [number, [number, number, number]][] = [
    [0, [235, 238, 243]],
    [50, [255, 225, 77]],
    [100, [217, 58, 43]],
  ];
  const h = Math.max(0, Math.min(100, heat));
  const i = h <= 50 ? 0 : 1;
  const [a, ca] = stops[i];
  const [b, cb] = stops[i + 1];
  const t = (h - a) / (b - a);
  const c = ca.map((v, k) => Math.round(v + (cb[k] - v) * t));
  return `rgb(${c[0]}, ${c[1]}, ${c[2]})`;
}

/** Weekly load heatmap. Each cell is one week; darker = more grade-weighted work expected that week. */
export function LoadHeatmap({ weeks, thisWeek }: { weeks: Stats["weeks"]; thisWeek: string }) {
  if (weeks.length === 0 || weeks.every((w) => w.heat === 0)) return <p className="muted mt-4">No upcoming graded work.</p>;
  return (
    <>
      <div className="mt-4 grid grid-cols-6 gap-1.5 sm:grid-cols-9 lg:grid-cols-12">
        {weeks.slice(0, 18).map((w) => (
          <Link
            key={w.week_start}
            href={`/calendar?d=${w.week_start}`}
            title={`Week of ${fmtDate(w.week_start, { month: "short", day: "numeric" })}: about ${w.hours} study hours, load ${w.heat}/100`}
            className={`flex aspect-square flex-col items-center justify-center rounded-md text-[10px] font-semibold transition-transform hover:scale-105 ${
              w.week_start === thisWeek ? "ring-2 ring-ink ring-offset-1" : ""
            } ${w.heat > 70 ? "text-white" : "text-ink"}`}
            style={{ background: heatColor(w.heat) }}
          >
            <span className="font-display text-sm font-extrabold leading-none">{fmtDate(w.week_start, { day: "numeric" })}</span>
            <span className="opacity-70">{fmtDate(w.week_start, { month: "short" })}</span>
          </Link>
        ))}
      </div>
      <div className="mt-2 flex items-center gap-2 text-[11px] text-ink-faint">
        <span>Light</span>
        <span className="h-2 flex-1 rounded-full" style={{ background: `linear-gradient(90deg, ${heatColor(0)}, ${heatColor(50)}, ${heatColor(100)})` }} />
        <span>Heavy</span>
      </div>
    </>
  );
}

/** Banner for the next crunch: several big deadlines close together, with when to start. */
export function CrunchBanner() {
  const [crunch, setCrunch] = useState<Crunch | null>(null);
  useEffect(() => {
    api<{ crunches: Crunch[] }>("/api/insights/crunch")
      .then((r) => setCrunch(r.crunches[0] ?? null))
      .catch(() => setCrunch(null));
  }, []);
  if (!crunch) return null;
  const first = [...crunch.suggestions].sort((a, b) => a.start_by.localeCompare(b.start_by))[0];
  const range =
    crunch.start === crunch.end
      ? fmtDate(crunch.start, { month: "short", day: "numeric" })
      : `${fmtDate(crunch.start, { month: "short", day: "numeric" })} to ${fmtDate(crunch.end, { month: "short", day: "numeric" })}`;
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-lg border border-redpen/30 bg-redpen-soft px-4 py-3 text-sm text-[#8F2419]">
      <Flame className="h-5 w-5 shrink-0" />
      <span className="min-w-0 flex-1">
        <b>Crunch ahead, {range}:</b> {crunch.tasks.length} big deadlines worth {Math.round(crunch.total_weight)}% of your grades, about{" "}
        {Math.round(crunch.total_hours)} hours of work.
        {first && (
          <>
            {" "}
            Start <b>{first.title}</b>{" "}
            {first.late_by_days > 0 ? `now (you're ${first.late_by_days} day${first.late_by_days === 1 ? "" : "s"} behind)` : first.start_by === toISODate(new Date()) ? "today" : `by ${fmtDate(first.start_by, { weekday: "short", month: "short", day: "numeric" })}`}.
          </>
        )}
      </span>
      <Link href={`/calendar?d=${crunch.start}`} className="font-semibold underline underline-offset-4">
        See the week
      </Link>
    </div>
  );
}

/** Upcoming work ranked by % of grade per estimated hour. */
export function PayoffCard() {
  const [rows, setRows] = useState<Priority[] | null>(null);
  useEffect(() => {
    api<{ priorities: Priority[] }>("/api/insights/priorities?limit=4")
      .then((r) => setRows(r.priorities.filter((p) => p.points_per_hour > 0)))
      .catch(() => setRows([]));
  }, []);
  if (!rows || rows.length === 0) return null;
  return (
    <section className="card">
      <h2 className="h2 flex items-center gap-2">
        <Gauge className="h-4 w-4 text-brand-600" /> Most grade per hour
      </h2>
      <p className="muted mt-0.5">Short on time? These pay off the most.</p>
      <ol className="mt-3 space-y-2.5">
        {rows.map((p) => (
          <li key={p.task_id}>
            <Link href={`/events?open=${p.task_id}`} className="flex items-baseline gap-2 text-sm hover:underline">
              <span className="min-w-0 flex-1 truncate">
                <b>{p.course_code}</b> {p.title}
              </span>
              <span className="tabular shrink-0 text-xs text-ink-soft">
                {+p.weight.toFixed(1)}% in {+p.hours.toFixed(1)}h
              </span>
            </Link>
          </li>
        ))}
      </ol>
    </section>
  );
}
