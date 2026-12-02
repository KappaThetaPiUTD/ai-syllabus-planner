"use client";

import { useEffect, useRef, useState } from "react";
import AppShell from "@/components/AppShell";
import Link from "next/link";
import { ArrowLeft, ArrowUp } from "lucide-react";
import Markdown from "@/components/Markdown";
import Mascot from "@/components/Mascot";
import { CourseChip, PageHeader, TypeBadge } from "@/components/ui";
import { api, fmtDate, providerName, type CalEvent } from "@/lib/api";

interface Msg {
  role: "user" | "assistant";
  text: string;
  events?: CalEvent[];
  method?: string;
}

const SUGGESTIONS = [
  "What do I have due next week?",
  "When are my exams?",
  "What's due this week?",
  "Which week is the busiest?",
  "Make me a study plan for my next exam",
];

export default function AssistantPage() {
  const [msgs, setMsgs] = useState<Msg[]>([
    { role: "assistant", text: "Ask me about your deadlines. For example: **What do I have due next week?**" },
  ]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);

  // Braces matter: an effect may only return a cleanup function, and newer browsers make
  // scrollIntoView() return a Promise, which React would try to call as cleanup ("destroy is not a function").
  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [msgs]);

  async function ask(question: string) {
    if (!question.trim() || busy) return;
    setMsgs((m) => [...m, { role: "user", text: question }]);
    setInput("");
    setBusy(true);
    try {
      const r = await api<{ answer: string; method: string; events: CalEvent[] }>("/api/assistant/ask", {
        method: "POST",
        json: { question },
      });
      setMsgs((m) => [...m, { role: "assistant", text: r.answer, events: r.events, method: r.method }]);
    } catch (e) {
      setMsgs((m) => [...m, { role: "assistant", text: `Sorry, something went wrong: ${(e as Error).message}` }]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <AppShell>
      <Link href="/dashboard" className="mb-4 inline-flex items-center gap-1.5 text-sm font-medium text-ink-soft hover:text-ink">
        <ArrowLeft className="h-4 w-4" /> Dashboard
      </Link>
      <PageHeader title="Ask Paige" sub="Answers come from the deadlines you've confirmed." />

      <section className="card flex h-[calc(100vh-15rem)] min-h-[440px] flex-col p-0">
        <div className="flex-1 space-y-5 overflow-y-auto px-4 py-6 sm:px-6" aria-live="polite">
          {msgs.map((m, i) =>
            m.role === "user" ? (
              <div key={i} className="flex justify-end">
                <div className="max-w-[80%] whitespace-pre-wrap rounded-xl rounded-br-md bg-brand-600 px-4 py-2.5 text-[15px] text-white">{m.text}</div>
              </div>
            ) : (
              <div key={i} className="flex gap-3">
                <Mascot className="h-9 w-9 shrink-0" />
                <div className="min-w-0 max-w-[85%] rounded-xl rounded-tl-md bg-paper px-4 py-2.5 text-[15px] leading-relaxed">
                  <Markdown text={m.text} />
                  {m.events && m.events.length > 0 && m.method !== "rules" && (
                    <div className="mt-3 space-y-1.5 border-t border-rule pt-3">
                      {m.events.slice(0, 6).map((e) => (
                        <div key={e.id} className="flex items-center gap-2 text-xs">
                          <span className="tabular w-[5.5rem] shrink-0 font-semibold">{fmtDate(e.due_date)}</span>
                          <CourseChip code={e.course_code} color={e.course_color} />
                          <span className="min-w-0 flex-1 truncate">{e.title}</span>
                          <TypeBadge type={e.type} />
                        </div>
                      ))}
                    </div>
                  )}
                  {m.method && (
                    <div className="mt-2 text-[11px] text-ink-faint">{m.method === "rules" ? "Rule-based answer" : `Answered by ${providerName(m.method)}`}</div>
                  )}
                </div>
              </div>
            ),
          )}
          {busy && (
            <div className="flex gap-3">
              <Mascot className="h-9 w-9 shrink-0" mood="reading" />
              <div className="flex items-center gap-1 rounded-xl rounded-tl-md bg-paper px-4 py-3" aria-label="Thinking">
                {[0, 1, 2].map((d) => (
                  <span key={d} className="h-1.5 w-1.5 animate-bounce rounded-full bg-ink-faint" style={{ animationDelay: `${d * 120}ms` }} />
                ))}
              </div>
            </div>
          )}
          <div ref={endRef} />
        </div>
        <div className="border-t border-rule p-3 sm:p-4">
          <div className="mb-3 flex gap-2 overflow-x-auto pb-1">
            {SUGGESTIONS.map((s) => (
              <button
                key={s}
                onClick={() => ask(s)}
                disabled={busy}
                className="shrink-0 rounded-full border border-rule px-3 py-1.5 text-xs font-medium text-ink-soft transition-colors hover:border-ink-faint hover:text-ink disabled:opacity-50"
              >
                {s}
              </button>
            ))}
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              ask(input);
            }}
            className="flex items-center gap-2 rounded-xl border border-rule bg-white p-1.5 pl-3 focus-within:border-brand-500 focus-within:ring-4 focus-within:ring-brand-100"
          >
            <input
              className="min-w-0 flex-1 bg-transparent text-[15px] outline-none placeholder:text-ink-faint"
              placeholder="Ask about your deadlines"
              aria-label="Your question"
              value={input}
              onChange={(e) => setInput(e.target.value)}
            />
            <button className="btn-primary h-9 w-9 p-0" disabled={busy || !input.trim()} aria-label="Send">
              <ArrowUp className="h-4 w-4" strokeWidth={2.5} />
            </button>
          </form>
        </div>
      </section>
    </AppShell>
  );
}
