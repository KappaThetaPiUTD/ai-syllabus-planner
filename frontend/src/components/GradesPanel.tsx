"use client";

import { useCallback, useEffect, useState } from "react";
import { Pencil, Plus, Trash2, X } from "lucide-react";
import { api } from "@/lib/api";
import { ErrorBox } from "./ui";

interface Cat {
  id: number;
  name: string;
  weight: number | null;
  weight_used: number;
  drop_lowest: number;
  bonus: boolean;
  percent: number | null;
  graded: number;
  remaining: number;
}
interface Entry {
  id: number;
  category_id: number | null;
  title: string;
  score: number | null;
  max_score: number;
  excused: boolean;
}
interface Grades {
  current: number | null;
  warnings: string[];
  categories: Cat[];
  entries: Entry[];
}
interface WhatIf {
  target: number;
  required: number | null;
  reachable: boolean;
  already_secured: boolean;
  floor: number;
  ceiling: number;
}
interface Forecast {
  mean: number;
  p10: number;
  p50: number;
  p90: number;
  letters: Record<string, number>;
  deterministic: boolean;
}

const fmt = (n: number) => `${+n.toFixed(1)}%`;

function letterOf(pct: number) {
  return pct >= 90 ? "A" : pct >= 80 ? "B" : pct >= 70 ? "C" : pct >= 60 ? "D" : "F";
}

export default function GradesPanel({ courseId, color }: { courseId: number; color: string }) {
  const [g, setG] = useState<Grades | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [target, setTarget] = useState(90);
  const [whatIf, setWhatIf] = useState<WhatIf | null>(null);
  const [fc, setFc] = useState<Forecast | null>(null);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<{ id?: number; name: string; weight: string; drop_lowest: string; bonus: boolean }[]>([]);
  const [entry, setEntry] = useState({ category_id: "", title: "", score: "", max_score: "100" });

  const load = useCallback(async () => {
    try {
      const [grades, f] = await Promise.all([
        api<Grades>(`/api/courses/${courseId}/grades`),
        api<Forecast>(`/api/courses/${courseId}/grades/forecast`),
      ]);
      setG(grades);
      setFc(f);
      setEntry((e) => ({ ...e, category_id: e.category_id || String(grades.categories[0]?.id ?? "") }));
    } catch (e) {
      setError((e as Error).message);
    }
  }, [courseId]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!g) return;
    const t = setTimeout(() => {
      api<WhatIf>(`/api/courses/${courseId}/grades/what-if?target=${target}`).then(setWhatIf).catch(() => setWhatIf(null));
    }, 250);
    return () => clearTimeout(t);
  }, [courseId, target, g]);

  async function run(fn: () => Promise<unknown>) {
    setError(null);
    try {
      await fn();
      await load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  function startEdit() {
    setDraft((g?.categories ?? []).map((c) => ({ id: c.id, name: c.name, weight: c.weight == null ? "" : String(c.weight), drop_lowest: String(c.drop_lowest), bonus: c.bonus })));
    setEditing(true);
  }

  const saveCats = () =>
    run(async () => {
      await api(`/api/courses/${courseId}/grades/categories`, {
        method: "PUT",
        json: draft
          .filter((d) => d.name.trim())
          .map((d) => ({ id: d.id, name: d.name.trim(), weight: d.weight === "" ? null : Number(d.weight), drop_lowest: Number(d.drop_lowest) || 0, bonus: d.bonus })),
      });
      setEditing(false);
    });

  const addEntry = (e: React.FormEvent) => {
    e.preventDefault();
    run(async () => {
      await api(`/api/courses/${courseId}/grades/entries`, {
        method: "POST",
        json: {
          category_id: entry.category_id ? Number(entry.category_id) : null,
          title: entry.title.trim() || "Score",
          score: entry.score === "" ? null : Number(entry.score),
          max_score: Number(entry.max_score) || 0,
        },
      });
      setEntry((x) => ({ ...x, title: "", score: "" }));
    });
  };

  if (!g) return <section className="card">{error ? <ErrorBox message={error} /> : <div className="h-24 animate-pulse rounded-lg bg-rule-soft" />}</section>;

  const byCat = (id: number | null) => g.entries.filter((e) => e.category_id === id);
  const letters = fc ? Object.entries(fc.letters).sort((a, b) => b[1] - a[1]) : [];

  return (
    <section className="card p-0">
      <div className="flex flex-wrap items-end justify-between gap-4 px-5 pt-5">
        <div>
          <h2 className="h2">Grades</h2>
          <p className="muted mt-0.5">Only you can see these. They&apos;re stored encrypted.</p>
        </div>
        <div className="text-right">
          <div className="tabular font-display text-5xl font-black leading-none">{g.current == null ? "–" : fmt(g.current)}</div>
          <div className="text-xs text-ink-soft">{g.current == null ? "no scores yet" : `current grade, ${letterOf(g.current)}`}</div>
        </div>
      </div>

      <div className="space-y-2 px-5 pt-3">
        <ErrorBox message={error} />
        {g.warnings.map((w) => (
          <p key={w} className="rounded-md bg-hi-soft px-3 py-1.5 text-xs text-[#5C4A00]">
            {w}
          </p>
        ))}
      </div>

      {/* categories */}
      <div className="px-5 pt-4">
        <div className="mb-2 flex items-center justify-between">
          <h3 className="text-sm font-bold">Categories</h3>
          {!editing && (
            <button className="btn-ghost py-1 text-xs" onClick={startEdit}>
              <Pencil className="h-3.5 w-3.5" /> Edit
            </button>
          )}
        </div>
        {editing ? (
          <div className="space-y-2">
            {draft.map((d, i) => (
              <div key={i} className="flex items-center gap-2">
                <input className="input flex-1 py-1.5" placeholder="Category" value={d.name} onChange={(e) => setDraft((x) => x.map((y, j) => (j === i ? { ...y, name: e.target.value } : y)))} />
                <input className="input w-20 py-1.5" placeholder="%" type="number" min="0" max="100" value={d.weight} onChange={(e) => setDraft((x) => x.map((y, j) => (j === i ? { ...y, weight: e.target.value } : y)))} aria-label="Weight %" />
                <input className="input w-20 py-1.5" placeholder="drop" type="number" min="0" value={d.drop_lowest} onChange={(e) => setDraft((x) => x.map((y, j) => (j === i ? { ...y, drop_lowest: e.target.value } : y)))} aria-label="Drop lowest" title="How many lowest scores are dropped" />
                <label className="flex items-center gap-1 text-xs text-ink-soft" title="Extra credit: added on top of 100%">
                  <input type="checkbox" className="accent-[#18203A]" checked={d.bonus} onChange={(e) => setDraft((x) => x.map((y, j) => (j === i ? { ...y, bonus: e.target.checked } : y)))} />
                  Bonus
                </label>
                <button className="btn-ghost p-1.5" onClick={() => setDraft((x) => x.filter((_, j) => j !== i))} aria-label="Remove category">
                  <X className="h-4 w-4" />
                </button>
              </div>
            ))}
            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <button className="btn-ghost py-1 text-xs" onClick={() => setDraft((x) => [...x, { name: "", weight: "", drop_lowest: "0", bonus: false }])}>
                <Plus className="h-3.5 w-3.5" /> Add category
              </button>
              <div className="flex gap-2">
                <button className="btn-secondary py-1.5" onClick={() => setEditing(false)}>
                  Cancel
                </button>
                <button className="btn-primary py-1.5" onClick={saveCats}>
                  Save
                </button>
              </div>
            </div>
            <p className="text-xs text-ink-soft">Leave a weight blank if the syllabus doesn&apos;t say; it shares what&apos;s left of 100%. Tick Bonus for extra credit, which is added on top of 100%.</p>
          </div>
        ) : g.categories.length === 0 ? (
          <p className="muted">No grading breakdown yet. Add categories like &quot;Exams 50%&quot;.</p>
        ) : (
          <ul className="divide-y divide-rule-soft">
            {g.categories.map((c) => (
              <li key={c.id} className="py-2.5">
                <div className="flex items-baseline gap-3 text-sm">
                  <span className="min-w-0 flex-1 font-semibold">
                    {c.name}
                    <span className="ml-2 font-normal text-ink-soft">
                      {fmt(c.weight_used)}
                      {c.bonus && " bonus, on top of 100%"}
                      {c.weight == null && " (assumed)"}
                      {c.drop_lowest > 0 && `, drops lowest ${c.drop_lowest}`}
                    </span>
                  </span>
                  <span className="tabular text-xs text-ink-soft">
                    {c.graded} graded{c.remaining ? `, ${c.remaining} to go` : ""}
                  </span>
                  <b className="tabular w-14 text-right">{c.percent == null ? "–" : fmt(c.percent)}</b>
                </div>
                {byCat(c.id).length > 0 && (
                  <div className="mt-1.5 flex flex-wrap gap-1.5">
                    {byCat(c.id).map((e) => (
                      <span key={e.id} className="group inline-flex items-center gap-1 rounded-md bg-paper px-2 py-0.5 text-xs">
                        {e.title}: <b className="tabular">{e.score == null ? "?" : `${+e.score}/${+e.max_score}`}</b>
                        <button
                          className="text-ink-faint opacity-0 hover:text-redpen group-hover:opacity-100"
                          onClick={() => run(() => api(`/api/grades/entries/${e.id}`, { method: "DELETE" }))}
                          aria-label={`Delete ${e.title}`}
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </span>
                    ))}
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

      {/* add a score */}
      {!editing && (
        <form onSubmit={addEntry} className="mx-5 mt-3 flex flex-wrap items-end gap-2 rounded-lg bg-paper p-3">
          <div className="min-w-[8rem] flex-1">
            <label className="label text-xs" htmlFor="g-title">
              Add a score
            </label>
            <input id="g-title" className="input py-1.5" placeholder="Quiz 4" value={entry.title} onChange={(e) => setEntry({ ...entry, title: e.target.value })} />
          </div>
          {g.categories.length > 0 && (
            <select className="input w-auto py-1.5" value={entry.category_id} onChange={(e) => setEntry({ ...entry, category_id: e.target.value })} aria-label="Category">
              {g.categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          )}
          <input className="input w-20 py-1.5" type="number" min="0" step="any" placeholder="Score" value={entry.score} onChange={(e) => setEntry({ ...entry, score: e.target.value })} aria-label="Score" required />
          <span className="pb-2 text-sm text-ink-soft">of</span>
          <input className="input w-20 py-1.5" type="number" min="0" step="any" value={entry.max_score} onChange={(e) => setEntry({ ...entry, max_score: e.target.value })} aria-label="Out of" />
          <button className="btn-primary py-1.5">Add</button>
        </form>
      )}

      {/* what-if + forecast */}
      <div className="mt-4 grid gap-4 border-t border-rule px-5 py-4 sm:grid-cols-2">
        <div>
          <h3 className="text-sm font-bold">What do I need?</h3>
          <label className="mt-2 flex items-center gap-2 text-sm">
            To finish with
            <input type="number" className="input w-20 py-1" min="0" max="150" value={target} onChange={(e) => setTarget(Number(e.target.value) || 0)} aria-label="Target grade %" />%
          </label>
          {whatIf && (
            <p className="mt-2 text-sm">
              {whatIf.already_secured ? (
                <>You&apos;ve already locked that in, even with 0 on everything left.</>
              ) : !whatIf.reachable ? (
                <>
                  Out of reach: the most you can finish with is <b>{fmt(whatIf.ceiling)}</b>.
                </>
              ) : whatIf.required == null ? (
                <>Nothing left to grade.</>
              ) : (
                <>
                  you need about <b className="font-display text-xl">{fmt(whatIf.required)}</b> on all remaining work.
                </>
              )}
            </p>
          )}
          {whatIf && <p className="mt-1 text-xs text-ink-faint">Range from here: {fmt(whatIf.floor)} to {fmt(whatIf.ceiling)}.</p>}
        </div>
        <div>
          <h3 className="text-sm font-bold">Likely final grade</h3>
          {fc && !fc.deterministic ? (
            <>
              <p className="mt-2 text-sm">
                Most likely <b>{fmt(fc.p50)}</b>, probably between {fmt(fc.p10)} and {fmt(fc.p90)}.
              </p>
              <ul className="mt-2 space-y-1">
                {letters.map(([l, p]) => (
                  <li key={l} className="flex items-center gap-2 text-xs">
                    <span className="w-3 font-bold">{l}</span>
                    <span className="h-2 flex-1 overflow-hidden rounded-full bg-rule-soft">
                      <span className="block h-2 rounded-full" style={{ width: `${p * 100}%`, background: color }} />
                    </span>
                    <span className="tabular w-10 text-right text-ink-soft">{Math.round(p * 100)}%</span>
                  </li>
                ))}
              </ul>
              <p className="mt-2 text-[11px] text-ink-faint">From {fc ? "thousands of" : ""} simulated semesters based on your scores so far.</p>
            </>
          ) : (
            <p className="muted mt-2">{fc?.deterministic ? `Final: ${fmt(fc.mean)}` : "Add a few scores to see a forecast."}</p>
          )}
        </div>
      </div>
    </section>
  );
}
