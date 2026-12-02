"use client";

import { useEffect, useState } from "react";
import { Plus, X } from "lucide-react";
import { api, fmtDate, type CalEvent, type RecallGrade, type Topic } from "@/lib/api";

const GRADES: { g: RecallGrade; label: string; hint: string }[] = [
  { g: "forgot", label: "Forgot", hint: "Couldn't recall it" },
  { g: "hard", label: "Hard", hint: "Got it, with effort" },
  { g: "good", label: "Good", hint: "Recalled it fine" },
  { g: "easy", label: "Easy", hint: "Knew it instantly" },
];

function status(t: Topic) {
  if (!t.studied) return { text: "Not studied yet", due: true };
  if (t.due) return { text: "Review today", due: true };
  return { text: t.next_review ? `Next review ${fmtDate(t.next_review)}` : "Reviewed", due: false };
}

/** Spaced review for an exam's topics (forgetting curve on the backend). */
export default function TopicsPanel({ event }: { event: CalEvent }) {
  const [topics, setTopics] = useState<Topic[] | null>(null);
  const [suggested, setSuggested] = useState<string[]>([]);
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function load() {
    try {
      const [t, s] = await Promise.all([
        api<{ topics: Topic[] }>(`/api/topics?event_id=${event.id}`),
        api<{ names: string[] }>(`/api/events/${event.id}/topics/suggest`),
      ]);
      setTopics(t.topics);
      setSuggested(s.names);
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [event.id]);

  async function add(names: string[]) {
    const clean = names.map((n) => n.trim()).filter(Boolean);
    if (!clean.length) return;
    await api("/api/topics", { method: "POST", json: { event_id: event.id, names: clean } });
    setName("");
    load();
  }

  async function grade(t: Topic, g: RecallGrade) {
    const updated = await api<Topic>(`/api/topics/${t.id}/review`, { method: "POST", json: { grade: g } });
    setTopics((ts) => ts?.map((x) => (x.id === t.id ? updated : x)) ?? null);
  }

  async function remove(t: Topic) {
    await api(`/api/topics/${t.id}`, { method: "DELETE" });
    setTopics((ts) => ts?.filter((x) => x.id !== t.id) ?? null);
  }

  if (topics === null) return null;
  const dueCount = topics.filter((t) => status(t).due).length;

  return (
    <section id="topics" className="card mt-6 max-w-3xl scroll-mt-6 print:hidden">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="h2">Topics to remember</h2>
        {topics.length > 0 && <span className="text-sm text-ink-soft">{dueCount ? `${dueCount} to review today` : "All caught up today"}</span>}
      </div>
      <p className="muted mt-0.5">
        After going over a topic, mark how well you remembered it. Reviews get spaced further apart as it sticks, with a last one the day before the {event.type}.
      </p>

      {topics.length > 0 && (
        <ul className="mt-4 divide-y divide-rule-soft">
          {topics.map((t) => {
            const st = status(t);
            return (
              <li key={t.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3">
                <div className="min-w-0 flex-1">
                  <div className="font-semibold">{t.name}</div>
                  <div className="mt-0.5 text-xs text-ink-soft">
                    <span className={st.due ? "rounded bg-hi px-1 font-semibold text-ink" : ""}>{st.text}</span>
                    {t.studied && t.recall_on_exam_if_planned !== null && (
                      <span className="ml-2">about {Math.round(t.recall_on_exam_if_planned * 100)}% recall on exam day if you keep up</span>
                    )}
                  </div>
                </div>
                <div className="flex items-center gap-1" role="group" aria-label={`How well did you remember ${t.name}?`}>
                  {GRADES.map(({ g, label, hint }) => (
                    <button
                      key={g}
                      title={hint}
                      onClick={() => grade(t, g)}
                      className={`rounded-md border px-2 py-1 text-xs font-semibold hover:border-ink ${g === "forgot" ? "border-redpen/30 text-[#A82A1E]" : "border-rule text-ink"}`}
                    >
                      {label}
                    </button>
                  ))}
                  <button onClick={() => remove(t)} className="ml-1 rounded p-1 text-ink-faint hover:text-ink" aria-label={`Remove ${t.name}`}>
                    <X className="h-4 w-4" />
                  </button>
                </div>
              </li>
            );
          })}
        </ul>
      )}

      {suggested.length > 0 && (
        <div className="mt-4">
          <p className="text-xs font-semibold text-ink-soft">From {event.has_study_sheet ? "your study sheet" : "the syllabus"}:</p>
          <div className="mt-1.5 flex flex-wrap gap-1.5">
            {suggested.map((n) => (
              <button key={n} onClick={() => add([n])} className="inline-flex items-center gap-1 rounded-md border border-dashed border-rule px-2 py-1 text-sm hover:border-ink">
                <Plus className="h-3.5 w-3.5" /> {n}
              </button>
            ))}
            {suggested.length > 1 && (
              <button onClick={() => add(suggested)} className="link px-1 text-sm">
                Add all
              </button>
            )}
          </div>
        </div>
      )}

      <form
        className="mt-4 flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          add([name]);
        }}
      >
        <input className="input flex-1" placeholder="Add a topic, e.g. AVL rotations" value={name} onChange={(e) => setName(e.target.value)} maxLength={200} aria-label="New topic" />
        <button className="btn-secondary" disabled={!name.trim()}>
          Add
        </button>
      </form>
      {error && <p className="mt-2 text-sm text-redpen">{error}</p>}
    </section>
  );
}
