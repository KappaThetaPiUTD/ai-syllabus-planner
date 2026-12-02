"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Check, FileUp, Plus, RotateCcw, X } from "lucide-react";
import { MathText } from "@/components/MathText";
import { api, fmtDate, type CalEvent, type MaterialsResult, type RecallGrade, type StudyItem } from "@/lib/api";

const GRADES: { g: RecallGrade; label: string }[] = [
  { g: "forgot", label: "Forgot" },
  { g: "hard", label: "Hard" },
  { g: "good", label: "Good" },
  { g: "easy", label: "Easy" },
];

function NotesForm({ event, onMade }: { event: CalEvent; onMade: (r: MaterialsResult) => void }) {
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const fd = new FormData();
    fd.append("text", text);
    if (file) fd.append("file", file);
    try {
      onMade(await api<MaterialsResult>(`/api/events/${event.id}/materials`, { method: "POST", body: fd }));
      setText("");
      setFile(null);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="mt-4 space-y-3">
      <textarea
        className="input min-h-[7rem] text-sm"
        placeholder="Paste your lecture notes for this exam…"
        value={text}
        onChange={(e) => setText(e.target.value)}
        aria-label="Notes"
      />
      <div className="flex flex-wrap items-center gap-2">
        <input ref={input} type="file" accept=".pdf,.txt" className="hidden" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        <button type="button" className="btn-secondary" onClick={() => input.current?.click()}>
          <FileUp className="h-4 w-4" /> {file ? file.name : "Or upload notes (PDF)"}
        </button>
        <button className="btn-primary" disabled={busy || (!file && text.trim().length < 80)}>
          {busy ? "Making cards… (about 20 s)" : "Make flashcards and practice"}
        </button>
      </div>
      <p className="text-xs text-ink-faint">Your notes are read once to make the cards and aren&apos;t saved. Every card points to the line of your notes it came from.</p>
      {error && <p className="text-sm text-redpen">{error}</p>}
    </form>
  );
}

function Flashcards({ cards, onGraded }: { cards: StudyItem[]; onGraded: (c: StudyItem) => void }) {
  // Due cards first; once they're done, the rest can be practised too.
  const queue = useMemo(() => [...cards.filter((c) => c.due), ...cards.filter((c) => !c.due)], [cards]);
  const [i, setI] = useState(0);
  const [flipped, setFlipped] = useState(false);
  const card = queue[i];
  const dueLeft = cards.filter((c) => c.due).length;

  async function grade(g: RecallGrade) {
    const updated = await api<StudyItem>(`/api/materials/${card.id}/review`, { method: "POST", json: { grade: g } });
    onGraded(updated);
    setFlipped(false);
    setI((n) => n + 1);
  }

  if (!card)
    return (
      <div className="rounded-lg border border-rule bg-paper p-6 text-center text-sm">
        <Check className="mx-auto h-6 w-6 text-[#166B46]" />
        <p className="mt-2 font-semibold">Done for now.</p>
        <p className="text-ink-soft">Cards come back as you start to forget them.</p>
        <button className="link mt-2" onClick={() => setI(0)}>
          Go through them again
        </button>
      </div>
    );

  return (
    <div>
      <div className="mb-2 flex justify-between text-xs text-ink-soft">
        <span>
          Card {i + 1} of {queue.length}
          {card.topic && <>, {card.topic}</>}
        </span>
        <span>{dueLeft ? `${dueLeft} due` : "Nothing due; practising ahead"}</span>
      </div>
      <button
        onClick={() => setFlipped((f) => !f)}
        className="flex min-h-[10rem] w-full flex-col items-center justify-center rounded-xl border-2 border-ink bg-white p-6 text-center shadow-lift"
        aria-label={flipped ? "Show the question" : "Show the answer"}
      >
        <span className="text-lg font-semibold">
          <MathText text={flipped ? card.answer : card.prompt} />
        </span>
        {!flipped && <span className="mt-3 text-xs text-ink-faint">Tap to see the answer</span>}
        {flipped && card.source && <span className="mt-4 max-w-prose text-xs text-ink-soft">From your notes: &ldquo;{card.source}&rdquo;</span>}
      </button>
      {flipped && (
        <div className="mt-3 flex flex-wrap justify-center gap-2" role="group" aria-label="How well did you remember it?">
          {GRADES.map(({ g, label }) => (
            <button key={g} onClick={() => grade(g)} className={`rounded-md border px-3 py-1.5 text-sm font-semibold hover:border-ink ${g === "forgot" ? "border-redpen/30 text-[#A82A1E]" : "border-rule"}`}>
              {label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function Practice({ questions, onRemove }: { questions: StudyItem[]; onRemove: (q: StudyItem) => void }) {
  const [picked, setPicked] = useState<Record<number, string>>({});
  const [shown, setShown] = useState<Record<number, boolean>>({});
  const right = questions.filter((q) => shown[q.id] && q.choices.length && picked[q.id] === q.answer).length;
  const checked = questions.filter((q) => shown[q.id] && q.choices.length).length;

  return (
    <div>
      {checked > 0 && (
        <p className="mb-3 text-sm text-ink-soft">
          {right} of {checked} right so far.{" "}
          <button className="link" onClick={() => { setPicked({}); setShown({}); }}>
            <RotateCcw className="mr-0.5 inline h-3.5 w-3.5" /> Start over
          </button>
        </p>
      )}
      <ol className="space-y-4">
        {questions.map((q, n) => {
          const done = shown[q.id];
          return (
            <li key={q.id} className="rounded-lg border border-rule p-4">
              <div className="flex gap-2">
                <span className="tabular font-bold text-ink-soft">{n + 1}.</span>
                <div className="min-w-0 flex-1">
                  <div className="font-semibold">
                    <MathText text={q.prompt} />
                  </div>
                  {q.topic && <div className="mt-0.5 text-xs text-ink-soft">{q.topic}</div>}
                  {q.choices.length > 0 && (
                    <div className="mt-2 space-y-1.5">
                      {q.choices.map((ch) => {
                        const isAnswer = done && ch === q.answer;
                        const wrong = done && picked[q.id] === ch && ch !== q.answer;
                        return (
                          <label key={ch} className={`flex cursor-pointer items-start gap-2 rounded-md border px-3 py-1.5 text-sm ${isAnswer ? "border-[#1F8A5B] bg-[#E6F4EC]" : wrong ? "border-redpen bg-redpen-soft" : "border-rule hover:bg-paper"}`}>
                            <input type="radio" name={`q${q.id}`} className="mt-0.5" checked={picked[q.id] === ch} disabled={done} onChange={() => setPicked((p) => ({ ...p, [q.id]: ch }))} />
                            <MathText text={ch} />
                          </label>
                        );
                      })}
                    </div>
                  )}
                  {done ? (
                    <div className="mt-2 text-sm">
                      {q.choices.length === 0 && (
                        <p>
                          <b>Answer:</b> <MathText text={q.answer} />
                        </p>
                      )}
                      {q.explanation && (
                        <p className="mt-1 text-ink-soft">
                          <MathText text={q.explanation} />
                        </p>
                      )}
                    </div>
                  ) : (
                    <button className="btn-secondary mt-2 px-3 py-1 text-sm" disabled={q.choices.length > 0 && !picked[q.id]} onClick={() => setShown((s) => ({ ...s, [q.id]: true }))}>
                      {q.choices.length ? "Check" : "Show answer"}
                    </button>
                  )}
                </div>
                <button onClick={() => onRemove(q)} className="h-fit rounded p-1 text-ink-faint hover:text-ink" aria-label="Remove this question">
                  <X className="h-4 w-4" />
                </button>
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

/** Flashcards and practice questions from the student's notes, on an exam's study page. */
export default function MaterialsPanel({ event }: { event: CalEvent }) {
  const [items, setItems] = useState<StudyItem[] | null>(null);
  const [tab, setTab] = useState<"cards" | "practice">("cards");
  const [adding, setAdding] = useState(false);
  const [last, setLast] = useState<MaterialsResult | null>(null);
  const [addedTopics, setAddedTopics] = useState<string[]>([]);

  useEffect(() => {
    api<{ items: StudyItem[] }>(`/api/events/${event.id}/materials`)
      .then((r) => setItems(r.items))
      .catch(() => setItems([]));
  }, [event.id]);

  if (items === null) return null;
  const cards = items.filter((i) => i.kind === "card");
  const questions = items.filter((i) => i.kind === "question");

  function made(r: MaterialsResult) {
    setItems((list) => [...(list ?? []), ...r.items]);
    setLast(r);
    setAdding(false);
  }

  async function addTopic(name: string) {
    await api("/api/topics", { method: "POST", json: { event_id: event.id, names: [name] } });
    setAddedTopics((t) => [...t, name]);
  }

  async function remove(q: StudyItem) {
    await api(`/api/materials/${q.id}`, { method: "DELETE" });
    setItems((list) => list?.filter((x) => x.id !== q.id) ?? null);
  }

  return (
    <section id="cards" className="card mt-6 max-w-3xl scroll-mt-6 print:hidden">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="h2">Flashcards and practice</h2>
        {items.length > 0 && !adding && (
          <button className="link inline-flex items-center gap-1 text-sm" onClick={() => setAdding(true)}>
            <Plus className="h-4 w-4" /> More from notes
          </button>
        )}
      </div>
      {items.length === 0 || adding ? (
        <>
          <p className="muted mt-0.5">Made from your own notes, matched to this {event.type}&apos;s topics.</p>
          <NotesForm event={event} onMade={made} />
        </>
      ) : null}

      {last && (
        <div className="mt-3 rounded-lg bg-paper px-3 py-2 text-sm">
          Made {last.items.filter((i) => i.kind === "card").length} cards and {last.items.filter((i) => i.kind === "question").length} questions.
          {last.dropped > 0 && ` Left out ${last.dropped} that didn't match your notes.`}
          {last.notes_truncated && " Your notes were long, so only the first part was used."}
          {last.suggested_topics.length > 0 && (
            <div className="mt-2 flex flex-wrap items-center gap-1.5">
              <span className="text-xs text-ink-soft">Topics in your notes that aren&apos;t on your list:</span>
              {last.suggested_topics.map((t) =>
                addedTopics.includes(t) ? (
                  <span key={t} className="text-xs font-semibold text-[#166B46]">
                    <Check className="inline h-3 w-3" /> {t}
                  </span>
                ) : (
                  <button key={t} onClick={() => addTopic(t)} className="inline-flex items-center gap-1 rounded-md border border-dashed border-rule bg-white px-2 py-0.5 text-xs hover:border-ink">
                    <Plus className="h-3 w-3" /> {t}
                  </button>
                ),
              )}
            </div>
          )}
        </div>
      )}

      {items.length > 0 && (
        <>
          <div className="mt-4 flex gap-1 border-b border-rule text-sm" role="tablist">
            {(
              [
                ["cards", `Flashcards ${cards.length}`],
                ["practice", `Practice ${questions.length}`],
              ] as const
            ).map(([k, label]) => (
              <button
                key={k}
                role="tab"
                aria-selected={tab === k}
                onClick={() => setTab(k)}
                className={`-mb-px border-b-2 px-3 py-2 font-semibold ${tab === k ? "border-ink text-ink" : "border-transparent text-ink-soft hover:text-ink"}`}
              >
                {label}
              </button>
            ))}
          </div>
          <div className="mt-4">
            {tab === "cards" ? (
              cards.length ? (
                <Flashcards cards={cards} onGraded={(c) => setItems((list) => list?.map((x) => (x.id === c.id ? c : x)) ?? null)} />
              ) : (
                <p className="muted">No flashcards yet.</p>
              )
            ) : questions.length ? (
              <Practice questions={questions} onRemove={remove} />
            ) : (
              <p className="muted">No practice questions yet.</p>
            )}
          </div>
          {cards.some((c) => !c.due) && tab === "cards" && (
            <p className="mt-3 text-xs text-ink-faint">
              Next card due {fmtDate(cards.filter((c) => !c.due).map((c) => c.next_review).sort()[0])}.
            </p>
          )}
        </>
      )}
    </section>
  );
}
