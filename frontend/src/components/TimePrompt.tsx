"use client";

import { useEffect, useRef, useState } from "react";
import { Clock, X } from "lucide-react";
import { api, type CalEvent } from "@/lib/api";

/** Ask "how long did it take?" after a deadline is checked off. Call from anywhere. */
export function askTime(e: Pick<CalEvent, "id" | "title" | "type">) {
  if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent("ask-time", { detail: e }));
}

const QUICK = [0.5, 1, 2, 3, 5, 8];

type Target = Pick<CalEvent, "id" | "title" | "type">;

function label(h: number) {
  return h < 1 ? `${h * 60} min` : `${h} h`;
}

/** Bottom-left card; mounted once in AppShell. Never blocks: ignoring it is fine. */
export default function TimePrompt() {
  const [target, setTarget] = useState<Target | null>(null);
  const [custom, setCustom] = useState("");
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>();

  useEffect(() => {
    function onAsk(ev: Event) {
      clearTimeout(timer.current);
      setTarget((ev as CustomEvent<Target>).detail);
      setCustom("");
      setDone(null);
      setError(null);
    }
    window.addEventListener("ask-time", onAsk);
    return () => {
      window.removeEventListener("ask-time", onAsk);
      clearTimeout(timer.current);
    };
  }, []);

  function close(after = 0) {
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setTarget(null), after);
  }

  async function send(hours: number) {
    if (!target || !(hours > 0) || hours > 100) {
      setError("Enter hours between 0 and 100.");
      return;
    }
    try {
      const r = await api<{ multiplier: number; samples: number; type: string }>(`/api/events/${target.id}/time`, { method: "POST", json: { hours } });
      const m = r.multiplier;
      const pace =
        Math.abs(m - 1) < 0.08
          ? `Your ${r.type} estimates look about right.`
          : `${r.type[0].toUpperCase() + r.type.slice(1)} estimates now assume ${m > 1 ? `${Math.round((m - 1) * 100)}% more` : `${Math.round((1 - m) * 100)}% less`} time.`;
      setDone(`Saved. ${pace}`);
      close(3500);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  if (!target) return null;
  return (
    <div role="dialog" aria-label="How long did it take?" className="fixed bottom-4 left-4 z-40 w-[min(22rem,calc(100vw-2rem))] rounded-xl border border-rule bg-white p-4 shadow-pop lg:left-[18rem]">
      <button onClick={() => close()} className="absolute right-2 top-2 rounded p-1 text-ink-faint hover:text-ink" aria-label="Skip">
        <X className="h-4 w-4" />
      </button>
      {done ? (
        <p className="pr-6 text-sm">{done}</p>
      ) : (
        <>
          <p className="flex items-center gap-2 pr-6 text-sm font-semibold">
            <Clock className="h-4 w-4 shrink-0 text-brand-600" /> How long did it take?
          </p>
          <p className="mt-0.5 line-clamp-2 pr-6 text-xs text-ink-soft">{target.title}. Your answers make future estimates fit you.</p>
          <div className="mt-3 flex flex-wrap gap-1.5">
            {QUICK.map((h) => (
              <button key={h} onClick={() => send(h)} className="rounded-md border border-rule px-2.5 py-1 text-sm font-semibold hover:border-ink hover:bg-paper">
                {label(h)}
              </button>
            ))}
          </div>
          <form
            className="mt-2 flex gap-2"
            onSubmit={(ev) => {
              ev.preventDefault();
              send(parseFloat(custom));
            }}
          >
            <input
              className="input h-9 flex-1 py-1 text-sm"
              inputMode="decimal"
              placeholder="Other, in hours (e.g. 1.5)"
              value={custom}
              onChange={(ev) => setCustom(ev.target.value)}
              aria-label="Hours it took"
            />
            <button className="btn-secondary h-9 px-3 py-1 text-sm" disabled={!custom}>
              Save
            </button>
          </form>
          {error && <p className="mt-2 text-xs text-redpen">{error}</p>}
        </>
      )}
    </div>
  );
}
