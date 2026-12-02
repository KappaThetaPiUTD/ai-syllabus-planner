"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AlertTriangle, ArrowRight, Repeat } from "lucide-react";
import { api, fmtClock, fmtDate, fmtMinutes, relativeDay, type StudyBlock, type StudySchedule } from "@/lib/api";

export function groupByDay(blocks: StudyBlock[]) {
  return blocks.reduce<Record<string, StudyBlock[]>>((m, b) => {
    (m[b.day] ||= []).push(b);
    return m;
  }, {});
}

function BlockRow({ b }: { b: StudyBlock }) {
  const review = b.kind === "review";
  const body = (
    <>
      <span className="tabular w-[3.75rem] shrink-0 pt-0.5 text-xs font-semibold text-ink-soft">{fmtClock(b.start)}</span>
      <span className={`w-1 shrink-0 self-stretch rounded-full ${review ? "bg-hi-deep" : "bg-brand-600"}`} aria-hidden />
      <span className="min-w-0 flex-1">
        <span className="line-clamp-2 block text-sm font-semibold leading-snug">
          {review && <Repeat className="mr-1 inline h-3.5 w-3.5 -translate-y-px text-[#7A6300]" aria-label="Review" />}
          {review ? b.title : `${b.course_code}: ${b.title}`}
        </span>
        <span className="block text-xs text-ink-soft">
          {fmtMinutes(b.minutes)}
          {b.due && !review && <>, due {relativeDay(b.due).toLowerCase()}</>}
          {b.due && review && <>, exam {relativeDay(b.due).toLowerCase()}</>}
        </span>
      </span>
    </>
  );
  const cls = "flex items-start gap-3 rounded-md px-2 py-2";
  return b.event_id ? (
    <Link href={`/events?open=${b.event_id}`} className={`${cls} hover:bg-paper`}>
      {body}
    </Link>
  ) : (
    <div className={cls}>{body}</div>
  );
}

export function DayList({ day, blocks, today }: { day: string; blocks: StudyBlock[]; today: string }) {
  const total = blocks.reduce((s, b) => s + b.minutes, 0);
  return (
    <div>
      <div className="flex items-baseline justify-between px-2">
        <h3 className={`text-sm font-bold ${day === today ? "text-ink" : "text-ink-soft"}`}>
          {day === today ? "Today" : fmtDate(day, { weekday: "long", month: "short", day: "numeric" })}
        </h3>
        <span className="tabular text-xs text-ink-faint">{fmtMinutes(total)}</span>
      </div>
      <div className="mt-1">
        {blocks.map((b) => (
          <BlockRow key={`${b.day}-${b.start}`} b={b} />
        ))}
      </div>
    </div>
  );
}

export function Shortfalls({ s }: { s: StudySchedule }) {
  if (!s.shortfalls.length) return null;
  return (
    <div className="rounded-lg border border-redpen/30 bg-redpen-soft px-3 py-2.5 text-sm text-[#7E2117]">
      <p className="flex items-center gap-2 font-semibold">
        <AlertTriangle className="h-4 w-4 shrink-0" /> Not enough free time for everything
      </p>
      <ul className="mt-1 space-y-0.5 pl-6 text-xs">
        {s.shortfalls.slice(0, 4).map((x) => (
          <li key={x.event_id}>
            {x.course_code} {x.title}: about {x.hours_short} h short before {fmtDate(x.due)}
          </li>
        ))}
      </ul>
      <p className="mt-1 pl-6 text-xs">
        Add free time or start earlier. <Link href="/plan#free-time" className="underline">Set free time</Link>
      </p>
    </div>
  );
}

/** Dashboard card: the next few days of study blocks. */
export function StudyPlanCard({ wide = false }: { wide?: boolean }) {
  const [s, setS] = useState<StudySchedule | null>(null);
  useEffect(() => {
    api<StudySchedule>("/api/schedule?days=7").then(setS).catch(() => setS(null));
  }, []);
  if (!s) return null;
  const days = Object.entries(groupByDay(s.blocks)).slice(0, wide ? 3 : 2);
  return (
    <section className="card">
      <div className="flex items-baseline justify-between">
        <Link href="/plan" className="h2 hover:underline">
          Study plan
        </Link>
        <Link href="/plan" className="link inline-flex items-center gap-1 text-sm">
          Full plan <ArrowRight className="h-4 w-4" />
        </Link>
      </div>
      {days.length === 0 ? (
        <p className="muted mt-3">Nothing to schedule this week.</p>
      ) : (
        <div className={wide ? "-mx-2 mt-3 grid gap-x-4 gap-y-3 sm:grid-cols-3" : "-mx-2 mt-3 space-y-3"}>
          {days.map(([day, blocks]) => (
            <DayList key={day} day={day} blocks={blocks} today={s.today} />
          ))}
        </div>
      )}
      {s.shortfalls.length > 0 && (
        <div className="mt-3">
          <Shortfalls s={s} />
        </div>
      )}
      {s.default_availability && (
        <p className="mt-3 border-t border-rule-soft pt-3 text-xs text-ink-soft">
          Using sample evenings as your free time. <Link href="/plan#free-time" className="link">Set yours</Link>
        </p>
      )}
    </section>
  );
}
