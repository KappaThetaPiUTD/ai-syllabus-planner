"use client";

import { useEffect, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import AppShell from "@/components/AppShell";
import { DayList, groupByDay, Shortfalls } from "@/components/StudyPlan";
import { ErrorBox, PageHeader, TypeBadge } from "@/components/ui";
import { api, type Availability, type FreeBlock, type Pace, type StudySchedule } from "@/lib/api";

const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function minutes(hhmm: string) {
  const [h, m] = hhmm.split(":").map(Number);
  return h * 60 + m;
}

function FreeTime({ onSaved }: { onSaved: () => void }) {
  const [avail, setAvail] = useState<Availability | null>(null);
  const [rows, setRows] = useState<FreeBlock[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    api<Availability>("/api/availability").then((a) => {
      setAvail(a);
      setRows(a.blocks);
    });
  }, []);

  const bad = rows.some((r) => !r.start || !r.end || minutes(r.end) <= minutes(r.start));
  const hours = rows.reduce((s, r) => s + Math.max(0, minutes(r.end) - minutes(r.start)), 0) / 60;

  function update(i: number, patch: Partial<FreeBlock>) {
    setSaved(false);
    setRows((rs) => rs.map((r, k) => (k === i ? { ...r, ...patch } : r)));
  }

  async function save() {
    setError(null);
    try {
      const a = await api<Availability>("/api/availability", { method: "PUT", json: { blocks: rows } });
      setAvail(a);
      setRows(a.blocks);
      setSaved(true);
      onSaved();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <section id="free-time" className="card scroll-mt-6">
      <h2 className="h2">Free time for studying</h2>
      <p className="muted mt-0.5">
        Weekly times you could study. Leave out classes and work. {avail?.default && "These are sample evenings until you save your own."}
      </p>
      <ul className="mt-4 space-y-2">
        {rows.map((r, i) => (
          <li key={i} className="flex items-center gap-1.5">
            <select className="input h-9 w-[4.75rem] px-2 py-1 text-sm" value={r.weekday} onChange={(e) => update(i, { weekday: Number(e.target.value) })} aria-label="Day">
              {WEEKDAYS.map((d, k) => (
                <option key={d} value={k} aria-label={d}>
                  {SHORT[k]}
                </option>
              ))}
            </select>
            <input type="time" className="input h-9 min-w-0 flex-1 px-2 py-1 text-sm" value={r.start} onChange={(e) => update(i, { start: e.target.value })} aria-label="From" />
            <span className="text-sm text-ink-soft" aria-hidden>–</span>
            <input type="time" className="input h-9 min-w-0 flex-1 px-2 py-1 text-sm" value={r.end} onChange={(e) => update(i, { end: e.target.value })} aria-label="Until" />
            <button className="btn-ghost h-9 shrink-0 px-1.5" onClick={() => { setSaved(false); setRows((rs) => rs.filter((_, k) => k !== i)); }} aria-label="Remove this block">
              <Trash2 className="h-4 w-4" />
            </button>
          </li>
        ))}
      </ul>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <button className="btn-secondary" onClick={() => { setSaved(false); setRows((rs) => [...rs, { weekday: rs.length ? (rs[rs.length - 1].weekday + 1) % 7 : 0, start: "18:00", end: "20:00" }]); }}>
          <Plus className="h-4 w-4" /> Add time
        </button>
        <button className="btn-primary" onClick={save} disabled={bad}>
          Save free time
        </button>
        <span className="tabular text-sm text-ink-soft">{hours.toFixed(1)} h a week</span>
        {saved && <span className="text-sm font-semibold text-[#166B46]">Saved. Plan updated.</span>}
      </div>
      {bad && <p className="mt-2 text-xs text-redpen">Each block needs to end after it starts.</p>}
      <ErrorBox message={error} />
    </section>
  );
}

function YourPace() {
  const [pace, setPace] = useState<Pace | null>(null);
  const [confirm, setConfirm] = useState(false);
  useEffect(() => {
    api<Pace>("/api/pace").then(setPace);
  }, []);
  if (!pace) return null;
  const learned = pace.types.filter((t) => t.samples > 0);

  async function reset() {
    setPace(await api<Pace>("/api/pace", { method: "DELETE" }));
    setConfirm(false);
  }

  return (
    <section className="card">
      <h2 className="h2">Your pace</h2>
      {pace.answers === 0 ? (
        <p className="muted mt-1">
          When you check off a deadline, say how long it took. After a few answers, estimates adjust to how fast you actually work.
        </p>
      ) : (
        <>
          <p className="muted mt-0.5">
            From {pace.answers} answer{pace.answers === 1 ? "" : "s"}. Estimates are multiplied by these.
          </p>
          <ul className="mt-3 divide-y divide-rule-soft">
            {learned.map((t) => (
              <li key={t.type} className="flex items-center gap-3 py-2">
                <TypeBadge type={t.type} />
                <span className="flex-1 text-xs text-ink-soft">
                  {t.samples} answer{t.samples === 1 ? "" : "s"}, likely {t.low}x to {t.high}x
                </span>
                <span className="tabular font-display text-xl font-extrabold">{t.multiplier}x</span>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-xs text-ink-soft">Types you haven&apos;t answered for follow your overall pace a little.</p>
          {confirm ? (
            <div className="mt-3 flex items-center gap-2 text-sm">
              <span>Forget every answer?</span>
              <button className="btn-danger px-3 py-1 text-sm" onClick={reset}>
                Forget them
              </button>
              <button className="btn-ghost px-3 py-1 text-sm" onClick={() => setConfirm(false)}>
                Keep
              </button>
            </div>
          ) : (
            <button className="link mt-3 text-sm" onClick={() => setConfirm(true)}>
              Start over
            </button>
          )}
        </>
      )}
    </section>
  );
}

export default function PlanPage() {
  const [s, setS] = useState<StudySchedule | null>(null);
  const [error, setError] = useState<string | null>(null);

  function load() {
    api<StudySchedule>("/api/schedule?days=14")
      .then(setS)
      .catch((e) => setError((e as Error).message));
  }
  useEffect(load, []);

  const days = s ? Object.entries(groupByDay(s.blocks)) : [];

  return (
    <AppShell>
      <PageHeader
        title="Study plan"
        sub={
          s
            ? `${s.planned_hours} h of study planned in the next two weeks, out of ${s.free_hours} h free. Earliest deadline first, with reviews before exams.`
            : "Work for each deadline, placed in your free time."
        }
      />
      <ErrorBox message={error} />
      <div className="grid gap-6 lg:grid-cols-[1fr_26rem]">
        <section className="card space-y-5">
          {s && <Shortfalls s={s} />}
          {s === null ? (
            <div className="space-y-2">
              {[0, 1, 2].map((i) => (
                <div key={i} className="h-12 animate-pulse rounded-lg bg-rule-soft" />
              ))}
            </div>
          ) : days.length === 0 ? (
            <p className="muted">Nothing to schedule in the next two weeks.</p>
          ) : (
            <div className="-mx-2 space-y-5">
              {days.map(([day, blocks]) => (
                <DayList key={day} day={day} blocks={blocks} today={s.today} />
              ))}
            </div>
          )}
        </section>
        <div className="space-y-6">
          <FreeTime onSaved={load} />
          <YourPace />
        </div>
      </div>
    </AppShell>
  );
}
