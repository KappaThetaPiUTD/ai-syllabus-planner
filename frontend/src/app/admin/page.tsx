"use client";

import { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import { useAuth } from "@/components/AuthProvider";
import { ErrorBox } from "@/components/ui";
import { api } from "@/lib/api";

/* Admin dashboard: how accurate the app's AI and math are. Every number is an anonymous aggregate
   (backend services/metrics.py); nothing here identifies a student. */

type Bin = { range: string; n: number; confidence: number | null; accuracy: number | null };
type Metrics = {
  days: number;
  extraction: {
    runs: Record<string, number | null | Record<string, number>> & { runs: number; by_method: Record<string, number> };
    calibration: { n: number; accuracy?: number; log_loss?: number; brier?: number; ece?: number; bins?: Bin[] };
    review_queue: Record<string, Record<string, number>>;
  };
  pace: Record<string, number | boolean | null>;
  grades: Record<string, number | boolean | null>;
  agent: { answers: number; outcomes: Record<string, number>; guard_pass_first: number | null; guard_fallback_rate: number | null; tools_per_answer: number | null; seconds: number | null };
  ai_calls: Record<string, { calls: number; success_rate: number; quota_errors: number; median_seconds: number | null }>;
  changes: { by_kind: Record<string, Record<string, number>>; auto_merged: number };
  materials: { sets: number; items: number; dropped_ungrounded: number; grounded_rate: number | null };
  volume: { students: number; syllabi: number; deadlines: number };
};

const pct = (v: unknown) => (typeof v === "number" ? `${Math.round(v * 1000) / 10}%` : "–");
const num = (v: unknown, d = 3) => (typeof v === "number" ? String(Math.round(v * 10 ** d) / 10 ** d) : "–");

export default function AdminPage() {
  const { user } = useAuth();
  const [days, setDays] = useState(30);
  const [m, setM] = useState<Metrics | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setError(null);
    api<Metrics>(`/api/admin/metrics?days=${days}`).then(setM).catch((e) => setError((e as Error).message));
  }, [days]);

  if (user && !user.is_admin) {
    return (
      <AppShell>
        <h1 className="h1">Accuracy</h1>
        <p className="mt-3 text-ink-soft">This page is for the people who run the app. Add your email to ADMIN_EMAILS on the server to see it.</p>
      </AppShell>
    );
  }

  const r = m?.extraction.runs;
  const cal = m?.extraction.calibration;

  return (
    <AppShell>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="h1">Accuracy</h1>
          <p className="mt-2 max-w-2xl text-[15px] text-ink-soft">
            How well the syllabus reader, Paige and the planner&apos;s math are doing, measured against what students kept, changed and logged. Totals over
            everyone only: no names, courses or text are stored, and numbers from fewer than 3 students are hidden.
          </p>
        </div>
        <div className="seg" role="group" aria-label="Time range">
          {[7, 30, 90, 365].map((d) => (
            <button key={d} aria-pressed={days === d} onClick={() => setDays(d)}>
              {d === 365 ? "Year" : `${d} days`}
            </button>
          ))}
        </div>
      </div>
      <ErrorBox message={error} />
      {!m && !error && <p className="muted mt-6">Loading…</p>}
      {m && r && cal && (
        <div className="mt-6 space-y-6">
          <p className="text-sm text-ink-soft">
            <b className="tabular text-ink">{m.volume.students}</b> students, <b className="tabular text-ink">{m.volume.syllabi}</b> syllabi,{" "}
            <b className="tabular text-ink">{m.volume.deadlines}</b> items in planners. Extraction and AI numbers cover the last {m.days} days.
          </p>

          <section className="card">
            <h2 className="h2">Syllabus reading</h2>
            <p className="mt-1 text-sm text-ink-soft">
              Recall: of the numbered items a syllabus names (HW4, Quiz 3, Exam II), the share that ended up extracted. Checked in code after every read; misses
              trigger a second, focused pass.
            </p>
            <div className="mt-4 grid gap-x-8 gap-y-4 sm:grid-cols-2 lg:grid-cols-4">
              <Stat label="Recall, first read" value={pct(r.recall_first)} />
              <Stat label="Recall, after second pass" value={pct(r.recall_final)} strong />
              <Stat label="Reads needing a second pass" value={pct(r.second_pass_rate)} note={`${r.second_pass_added ?? 0} items recovered`} />
              <Stat label="Quotes found in the syllabus" value={pct(r.grounded_rate)} note="Others go to the review queue" />
              <Stat label="Reads" value={String(r.runs)} note={Object.entries(r.by_method).map(([k, v]) => `${k} ${v}`).join(", ") || "none yet"} />
              <Stat label="Items per syllabus" value={num(r.events_per_run, 1)} note={`${r.undated ?? 0} without a date yet`} />
              <Stat label="Fell back to rules" value={pct(r.fallback_rate)} />
              <Stat label="Seconds per read" value={num(r.seconds, 1)} />
            </div>
          </section>

          <section className="card">
            <h2 className="h2">Is the AI&apos;s confidence honest?</h2>
            <p className="mt-1 text-sm text-ink-soft">
              Each extracted deadline has a confidence. It counts as right if the student kept it without changing the title, type, date, time or weight, and
              didn&apos;t delete it later. A well calibrated reader is right 90% of the time when it says 0.9.
            </p>
            {cal.n === 0 ? (
              <p className="mt-4 text-sm text-ink-soft">No confirmed AI-read deadlines yet.</p>
            ) : (
              <div className="mt-4 grid gap-8 lg:grid-cols-[1fr_16rem]">
                <Reliability bins={cal.bins ?? []} />
                <dl className="space-y-3 text-sm">
                  <Loss name="Kept unchanged" value={pct(cal.accuracy)} hint={`${cal.n} items`} />
                  <Loss name="Log loss" value={num(cal.log_loss)} hint="−mean[y ln p + (1−y) ln(1−p)]. 0.69 is a coin flip." />
                  <Loss name="Brier score" value={num(cal.brier)} hint="mean (p − y)². 0.25 is a coin flip." />
                  <Loss name="Calibration error (ECE)" value={num(cal.ece)} hint="Weighted gap between confidence and accuracy, 5 bins." />
                </dl>
              </div>
            )}
            {Object.keys(m.extraction.review_queue).length > 0 && (
              <Table
                className="mt-6"
                caption="Review queue: what students did with flagged values"
                head={["Flagged value", "Right as read", "Fixed", "Removed", "Actually wrong"]}
                rows={Object.entries(m.extraction.review_queue).map(([k, v]) => { const ok = v.confirmed ?? 0, ed = v.edited ?? 0, rm = v.removed ?? 0; return [k, ok, ed, rm, pct((ed + rm) / Math.max(1, ok + ed + rm))]; })}
              />
            )}
          </section>

          <div className="grid gap-6 lg:grid-cols-2">
            <section className="card">
              <h2 className="h2">Time estimates</h2>
              <p className="mt-1 text-sm text-ink-soft">
                Each logged &quot;how long did it take&quot; is predicted from that student&apos;s earlier logs only, so this is the error students actually saw.
                Error is on the log scale: RMSE 0.69 means estimates were typically off by 2×.
              </p>
              {typeof m.pace.rmse_log_model === "number" ? (
                <>
                  <Compare
                    unit="RMSE of ln(actual / estimate)"
                    model={m.pace.rmse_log_model as number}
                    baseline={m.pace.rmse_log_baseline as number}
                    modelLabel="Learned pace"
                    baselineLabel="Plain estimate"
                  />
                  <p className="mt-3 text-sm text-ink-soft">
                    Mean absolute % error {pct(m.pace.mape_model)} vs {pct(m.pace.mape_baseline)}, from {m.pace.n} logs by {m.pace.students} students.
                  </p>
                </>
              ) : (
                <Hidden n={m.pace.n as number} />
              )}
            </section>
            <section className="card">
              <h2 className="h2">Grade forecasts</h2>
              <p className="mt-1 text-sm text-ink-soft">
                Each new score is predicted from the earlier scores in its category: the forecast&apos;s shrunk average against a plain running average.
              </p>
              {typeof m.grades.mae_points_model === "number" ? (
                <>
                  <Compare
                    unit="Mean absolute error, percentage points"
                    model={m.grades.mae_points_model as number}
                    baseline={m.grades.mae_points_baseline as number}
                    modelLabel="Shrunk average"
                    baselineLabel="Running average"
                  />
                  <p className="mt-3 text-sm text-ink-soft">From {m.grades.n} scores.</p>
                </>
              ) : (
                <Hidden n={m.grades.n as number} />
              )}
            </section>
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            <section className="card">
              <h2 className="h2">Paige&apos;s answers</h2>
              <p className="mt-1 text-sm text-ink-soft">
                Every model answer is checked against the planner data; dates or numbers that aren&apos;t there get one rewrite, then a built-from-data answer.
              </p>
              <div className="mt-4 grid grid-cols-2 gap-4">
                <Stat label="Passed the check first time" value={pct(m.agent.guard_pass_first)} strong />
                <Stat label="Replaced by a data answer" value={pct(m.agent.guard_fallback_rate)} />
                <Stat label="Tools per answer" value={num(m.agent.tools_per_answer, 1)} />
                <Stat label="Seconds per answer" value={num(m.agent.seconds, 1)} />
              </div>
              <Table className="mt-5" caption={`${m.agent.answers} answers by how they were made`} head={["Outcome", "Answers"]} rows={Object.entries(m.agent.outcomes).map(([k, v]) => [OUTCOMES[k] ?? k, v])} />
            </section>
            <section className="card">
              <h2 className="h2">AI models</h2>
              <Table
                className="mt-3"
                caption="Calls per model (prompts and answers are never stored)"
                head={["Model", "Calls", "Success", "Quota errors", "Median s"]}
                rows={Object.entries(m.ai_calls).map(([k, v]) => [k, v.calls, pct(v.success_rate), v.quota_errors, num(v.median_seconds, 2)])}
              />
              <h3 className="mt-6 text-sm font-bold">Canvas matching and flashcards</h3>
              <p className="mt-1 text-sm text-ink-soft">
                {m.changes.auto_merged} duplicates merged automatically. Flashcards: {m.materials.items} made in {m.materials.sets} sets,{" "}
                {m.materials.dropped_ungrounded} dropped for not quoting the notes
                {m.materials.grounded_rate !== null && ` (${pct(m.materials.grounded_rate)} grounded)`}.
              </p>
              {Object.keys(m.changes.by_kind).length > 0 && (
                <Table
                  className="mt-3"
                  caption="Proposed changes by what students decided"
                  head={["Proposal", "Accepted", "Rejected", "Pending", "Precision"]}
                  rows={Object.entries(m.changes.by_kind).map(([k, v]) => {
                    const a = v.accepted ?? 0, r = v.rejected ?? 0;
                    return [k.replace(":", ", "), a, r, v.pending ?? 0, a + r ? pct(a / (a + r)) : "–"];
                  })}
                />
              )}
            </section>
          </div>
        </div>
      )}
    </AppShell>
  );
}

const OUTCOMES: Record<string, string> = {
  verified: "AI, checked",
  repaired: "AI, fixed after check",
  guard_fallback: "Data answer after failed check",
  local: "Grades, answered locally",
  no_ai: "No AI configured",
  quota: "Free AI limit reached",
  limit: "Daily question limit",
  error: "AI error",
};

function Stat({ label, value, note, strong }: { label: string; value: string; note?: string; strong?: boolean }) {
  return (
    <div>
      <div className="text-sm text-ink-soft">{label}</div>
      <div className={`tabular mt-0.5 font-display text-2xl font-bold ${strong ? "text-ink" : "text-ink"}`}>
        {strong ? <span className="hl">{value}</span> : value}
      </div>
      {note && <div className="mt-0.5 text-xs text-ink-faint">{note}</div>}
    </div>
  );
}

function Loss({ name, value, hint }: { name: string; value: string; hint: string }) {
  return (
    <div>
      <dt className="flex justify-between gap-3">
        <span className="font-semibold">{name}</span>
        <span className="tabular font-bold">{value}</span>
      </dt>
      <dd className="text-xs text-ink-faint">{hint}</dd>
    </div>
  );
}

function Hidden({ n }: { n: number }) {
  return (
    <p className="mt-4 text-sm text-ink-soft">
      {n ? `${n} data point${n === 1 ? "" : "s"} so far, from fewer than 3 students, so they're hidden.` : "No data yet."}
    </p>
  );
}

function Table({ caption, head, rows, className = "" }: { caption: string; head: string[]; rows: (string | number)[][]; className?: string }) {
  return (
    <table className={`w-full text-sm ${className}`}>
      <caption className="mb-2 text-left text-sm font-bold">{caption}</caption>
      <thead>
        <tr className="border-b border-rule text-left text-ink-soft">
          {head.map((h, i) => (
            <th key={h} className={`py-1.5 font-medium ${i ? "text-right" : ""}`}>
              {h}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.length === 0 && (
          <tr>
            <td colSpan={head.length} className="py-2 text-ink-faint">
              None yet
            </td>
          </tr>
        )}
        {rows.map((r) => (
          <tr key={String(r[0])} className="border-b border-rule-soft">
            {r.map((c, i) => (
              <td key={i} className={`py-1.5 ${i ? "tabular text-right" : ""}`}>
                {c}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Model vs baseline: two thin bars on one shared scale, each labeled by name and value. */
function Compare({ unit, model, baseline, modelLabel, baselineLabel }: { unit: string; model: number; baseline: number; modelLabel: string; baselineLabel: string }) {
  const max = Math.max(model, baseline) || 1;
  const better = baseline > 0 ? 1 - model / baseline : 0;
  const bars = [
    { label: modelLabel, v: model, color: "#2440C9" },
    { label: baselineLabel, v: baseline, color: "#8A92A6" },
  ];
  return (
    <figure className="mt-4">
      <figcaption className="mb-2 text-xs text-ink-faint">{unit}, lower is better</figcaption>
      <div className="space-y-2">
        {bars.map((b) => (
          <div key={b.label} className="grid grid-cols-[8rem_1fr_3.5rem] items-center gap-3 text-sm" title={`${b.label}: ${num(b.v)}`}>
            <span className="truncate text-ink-soft">{b.label}</span>
            <span className="h-3 rounded-r" style={{ width: `${(b.v / max) * 100}%`, background: b.color, minWidth: 2 }} />
            <span className="tabular text-right font-semibold">{num(b.v)}</span>
          </div>
        ))}
      </div>
      <p className="mt-2 text-sm">
        {better >= 0 ? (
          <>
            <b>{pct(better)}</b> less error than the baseline.
          </>
        ) : (
          <>
            <b className="text-redpen">{pct(-better)} more error</b> than the baseline: the model needs tuning.
          </>
        )}
      </p>
    </figure>
  );
}

/** Reliability diagram: for each confidence bin, the share of items that were right. Bars on the
    dashed diagonal are perfectly calibrated; below it, the AI was overconfident. */
function Reliability({ bins }: { bins: Bin[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 420, H = 220, L = 36, B = 30, T = 8, R = 12;
  const w = W - L - R, h = H - T - B;
  const x = (v: number) => L + v * w;
  const y = (v: number) => T + (1 - v) * h;
  const edges = [0, 0.5, 0.7, 0.85, 0.95, 1];
  const hb = hover !== null ? bins[hover] : null;
  return (
    <figure className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Reliability diagram: share right by AI confidence">
        {[0, 0.25, 0.5, 0.75, 1].map((t) => (
          <g key={t}>
            <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} stroke="#EBEEF3" />
            <text x={L - 6} y={y(t) + 4} textAnchor="end" fontSize="10" fill="#8A92A6">
              {t * 100}%
            </text>
          </g>
        ))}
        {bins.map((b, i) => {
          const x0 = x(edges[i]) + 1, x1 = x(edges[i + 1]) - 1;
          const acc = b.accuracy ?? 0;
          return (
            <g key={b.range} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
              <rect x={x0} y={T} width={x1 - x0} height={h} fill="transparent" />
              {b.n > 0 && (
                <path
                  d={`M${x0},${y(0)} V${y(acc) + 4} Q${x0},${y(acc)} ${x0 + 4},${y(acc)} H${x1 - 4} Q${x1},${y(acc)} ${x1},${y(acc) + 4} V${y(0)} Z`}
                  fill="#2440C9"
                  opacity={hover === null || hover === i ? 1 : 0.55}
                />
              )}
            </g>
          );
        })}
        {edges.map((e) => (
          <text key={e} x={x(e)} y={H - 12} textAnchor="middle" fontSize="10" fill="#5B6478">
            {e}
          </text>
        ))}
        <line x1={x(0)} y1={y(0)} x2={x(1)} y2={y(1)} stroke="#18203A" strokeWidth="1.5" strokeDasharray="4 4" />
        <line x1={L} x2={W - R} y1={y(0)} y2={y(0)} stroke="#8A92A6" />
        <text x={L} y={H - 1} fontSize="10" fill="#8A92A6">
          AI confidence
        </text>
      </svg>
      <figcaption className="mt-1 flex flex-wrap gap-x-4 text-xs text-ink-soft">
        <span className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-sm bg-[#2440C9]" /> Share kept unchanged
        </span>
        <span className="flex items-center gap-1.5">
          <span className="w-4 border-t-[1.5px] border-dashed border-ink" /> Perfectly calibrated
        </span>
      </figcaption>
      {hb && (
        <div className="pointer-events-none absolute right-2 top-2 rounded-md border border-rule bg-white px-3 py-2 text-xs shadow-lift">
          <div className="font-bold">Confidence {hb.range}</div>
          <div className="tabular text-ink-soft">
            {hb.n} items, avg confidence {num(hb.confidence, 2)}, right {pct(hb.accuracy)}
          </div>
        </div>
      )}
      <table className="sr-only">
        <caption>Calibration bins</caption>
        <tbody>
          {bins.map((b) => (
            <tr key={b.range}>
              <td>{b.range}</td>
              <td>{b.n}</td>
              <td>{pct(b.accuracy)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </figure>
  );
}
