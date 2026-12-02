"use client";

/**
 * Paige, the walking assistant.
 *
 * Lives at the bottom of every logged-in page. It wanders along the bottom edge, follows the cursor
 * with its eyes, blinks, naps when you're away, cheers when you finish something, and opens a chat
 * when clicked. Drag it anywhere; hide it from the chat panel. Calm when "reduce motion" is on.
 *
 * Other pages talk to it with buddy("done" | "reading" | "found" | "idle", {...}).
 */
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowUp, EyeOff, Maximize2, X } from "lucide-react";
import { answerSource, api, daysUntil, recentHistory, relativeDay, toISODate, type AskResult, type CalEvent, type Stats } from "@/lib/api";
import { useAuth } from "./AuthProvider";
import Markdown from "./Markdown";
import Mascot, { type BuddyMood } from "./Mascot";

type BuddyEvent = "done" | "reading" | "found" | "idle";

export function buddy(type: BuddyEvent, detail: Record<string, unknown> = {}) {
  if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent("buddy", { detail: { type, ...detail } }));
}

type Bubble = { text: string; href?: string; cta?: string } | null;
type Msg = { role: "user" | "assistant"; text: string; method?: string; verified?: boolean };

const SIDEBAR = 272; // desktop sidebar width (w-[17rem])
const HIDDEN_ON = ["/", "/login", "/signup", "/forgot-password", "/reset-password", "/assistant"];
const CHEERS = ["Nice! One less thing.", "Done and dusted.", "Look at you go.", "Checked off. Love to see it.", "That's one for the books."];
const QUICK = ["What's due this week?", "When is my next exam?", "Make me a study plan"];
const SLEEP_AFTER = 90_000;

function store(key: string, value?: string | null) {
  try {
    if (value === undefined) return localStorage.getItem(key);
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch {
    /* private mode etc. */
  }
  return null;
}

/** Mounted once in the root layout; shows Paige only for logged-in pages. */
export default function BuddyHost() {
  const { user } = useAuth();
  const pathname = usePathname();
  if (!user || HIDDEN_ON.includes(pathname)) return null;
  return <Buddy pathname={pathname} firstName={user.name?.split(" ")[0] ?? ""} />;
}

function Buddy({ pathname, firstName }: { pathname: string; firstName: string }) {
  const [ready, setReady] = useState(false);
  const [size, setSize] = useState(76);
  const [pos, setPos] = useState({ x: 0, y: 16 });
  const [facing, setFacing] = useState<1 | -1>(-1);
  const [walking, setWalking] = useState(false);
  const [moveMs, setMoveMs] = useState(0);
  const [hopKey, setHopKey] = useState(0);
  const [tempMood, setTempMood] = useState<BuddyMood | null>(null);
  const [reading, setReading] = useState(false);
  const [sleeping, setSleeping] = useState(false);
  const [look, setLook] = useState({ x: 0, y: 0 });
  const [bubble, setBubble] = useState<Bubble>(null);
  const [open, setOpen] = useState(false);
  const [hidden, setHidden] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [hover, setHover] = useState(false);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [talking, setTalking] = useState(false);
  const [calm, setCalm] = useState(false); // reduced motion or small screen: no wandering

  const ref = useRef<HTMLDivElement>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const lastActive = useRef(Date.now());
  const drag = useRef<{ dx: number; dy: number; sx: number; sy: number; moved: boolean } | null>(null);
  const timers = useRef<number[]>([]);
  const justDragged = useRef(false);
  const live = useRef({ open, dragging, sleeping, busy, hover, pos, bubble });
  live.current = { open, dragging, sleeping, busy, hover, pos, bubble };

  // The review page has a sticky "Confirm" bar at the bottom: stand on top of it.
  const floor = pathname.startsWith("/review") ? 84 : 16;

  const later = useCallback((fn: () => void, ms: number) => {
    timers.current.push(window.setTimeout(fn, ms));
  }, []);

  const bounds = useCallback(() => {
    const w = window.innerWidth;
    return { lo: w >= 1024 ? SIDEBAR + 16 : 12, hi: w - size - 12 };
  }, [size]);

  const hop = () => setHopKey((k) => k + 1);

  const say = useCallback(
    (b: Bubble, ms = 6000) => {
      setBubble(b);
      if (b)
        later(() => {
          // don't yank it away while the pointer is on it
          if (!live.current.hover && live.current.bubble === b) setBubble(null);
          else if (live.current.bubble === b) later(() => setBubble((cur) => (cur === b ? null : cur)), 4000);
        }, ms);
    },
    [later],
  );

  // ---------- setup: position, preferences ----------
  useEffect(() => {
    const small = window.innerWidth < 640;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const sz = small ? 60 : 76;
    setSize(sz);
    setCalm(small || reduced);
    setHidden(store("buddy:hidden") === "1");
    let x = window.innerWidth - sz - 24;
    let y = floor;
    try {
      const saved = JSON.parse(store("buddy:pos") ?? "null");
      if (saved && typeof saved.x === "number") {
        x = saved.x;
        y = saved.y;
      }
    } catch {
      /* ignore */
    }
    const lo = window.innerWidth >= 1024 ? SIDEBAR + 16 : 12;
    setPos({ x: Math.min(Math.max(x, lo), window.innerWidth - sz - 12), y: Math.min(Math.max(y, floor), window.innerHeight - sz - 12) });
    setReady(true);
    const t = timers.current;
    return () => t.forEach(clearTimeout);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Stay on the floor of whichever page we're on.
  useEffect(() => {
    setPos((p) => (p.y < floor ? { ...p, y: floor } : p));
  }, [floor]);

  // Keep it on screen when the window is resized.
  useEffect(() => {
    const onResize = () => {
      const { lo, hi } = bounds();
      setPos((p) => ({ x: Math.min(Math.max(p.x, lo), hi), y: Math.min(p.y, window.innerHeight - size - 12) }));
    };
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [bounds, size]);

  // ---------- wandering ----------
  useEffect(() => {
    if (!ready || hidden || calm) return;
    let t = 0;
    const schedule = () => {
      t = window.setTimeout(step, 11_000 + Math.random() * 15_000);
    };
    const step = () => {
      const s = live.current;
      if (s.open || s.dragging || s.sleeping || s.busy || s.hover || s.bubble || s.pos.y > floor + 4) return schedule();
      const { lo, hi } = bounds();
      const target = lo + Math.random() * Math.max(0, hi - lo);
      const dist = Math.abs(target - s.pos.x);
      if (dist < 60) return schedule();
      const ms = Math.min(8000, (dist / 75) * 1000);
      setFacing(target > s.pos.x ? 1 : -1);
      setMoveMs(ms);
      setWalking(true);
      setPos((p) => ({ ...p, x: target }));
      t = window.setTimeout(() => {
        setWalking(false);
        setMoveMs(0);
        schedule();
      }, ms);
    };
    schedule();
    return () => clearTimeout(t);
  }, [ready, hidden, calm, floor, bounds]);

  // ---------- eyes follow the cursor; naps when you're away ----------
  useEffect(() => {
    if (!ready || hidden) return;
    let frame = 0;
    let mx = 0;
    let my = 0;
    const onMove = (e: PointerEvent) => {
      mx = e.clientX;
      my = e.clientY;
      wake();
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        const r = ref.current?.getBoundingClientRect();
        if (!r) return;
        const dx = (mx - (r.left + r.width / 2)) / 260;
        const dy = (my - (r.top + r.height / 3)) / 260;
        setLook({ x: Math.max(-1, Math.min(1, dx)), y: Math.max(-1, Math.min(1, dy)) });
      });
    };
    const wake = () => {
      lastActive.current = Date.now();
      if (live.current.sleeping) {
        setSleeping(false);
        hop();
        say({ text: "Oh! I'm up, I'm up." }, 2500);
      }
    };
    const onKey = () => wake();
    const nap = window.setInterval(() => {
      const s = live.current;
      if (!s.sleeping && !s.open && !s.busy && Date.now() - lastActive.current > SLEEP_AFTER) {
        setSleeping(true);
        setBubble(null);
      }
    }, 5000);
    window.addEventListener("pointermove", onMove);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("keydown", onKey);
      clearInterval(nap);
      cancelAnimationFrame(frame);
    };
  }, [ready, hidden, say]);

  // ---------- reactions to what happens in the app ----------
  useEffect(() => {
    const on = (e: Event) => {
      const d = (e as CustomEvent).detail as { type: BuddyEvent; text?: string; count?: number };
      lastActive.current = Date.now();
      setSleeping(false);
      if (d.type === "done") {
        setTempMood("excited");
        hop();
        say({ text: d.text ?? CHEERS[Math.floor(Math.random() * CHEERS.length)] }, 2800);
        later(() => setTempMood(null), 2200);
      } else if (d.type === "reading") {
        setReading(true);
        say({ text: "Reading it now. Give me a few seconds…" }, 4000);
      } else if (d.type === "found") {
        setReading(false);
        setTempMood("excited");
        hop();
        say({ text: d.text ?? `Found ${d.count ?? "your"} deadlines! Check them over before they're saved.` }, 5000);
        later(() => setTempMood(null), 2500);
      } else {
        setReading(false);
        if (d.text) say({ text: d.text }, 5000);
      }
    };
    window.addEventListener("buddy", on);
    return () => window.removeEventListener("buddy", on);
  }, [say, later]);

  // ---------- hello (once per visit) ----------
  useEffect(() => {
    if (!ready || hidden) return;
    // Decide inside the timer (and cancel it on cleanup) so a double-run effect can't greet twice
    // or mark the intro as seen without showing it.
    const id = window.setTimeout(async () => {
      if (sessionStorage.getItem("buddy:greeted")) return;
      sessionStorage.setItem("buddy:greeted", "1");
      const first = store("buddy:met") !== "1";
      store("buddy:met", "1");
      setTempMood("excited");
      hop();
      later(() => setTempMood(null), 1800);
      if (first) {
        say({ text: `Hi${firstName ? ` ${firstName}` : ""}! I'm Paige. I read your syllabi. Click me to ask about your deadlines, or drag me out of the way.` }, 10_000);
        return;
      }
      try {
        const today = toISODate(new Date());
        const [stats, exams] = await Promise.all([
          api<Stats>("/api/events/stats"),
          api<CalEvent[]>(`/api/events?confirmed=true&deadlines=true&completed=false&type=exam&start=${today}`),
        ]);
        const ex = exams[0];
        if (ex && daysUntil(ex.due_date) <= 7)
          say({ text: `${ex.course_code} ${ex.title} is ${relativeDay(ex.due_date).toLowerCase()}. Want a study sheet?`, href: `/study/${ex.id}`, cta: "Make one" }, 9000);
        else if (stats.overdue)
          say({ text: `You have ${stats.overdue} overdue. Finished any of them?`, href: "/events?show=overdue", cta: "Check them off" }, 9000);
        else if (stats.due_this_week) say({ text: stats.due_this_week === 1 ? "1 thing due in the next 7 days. Ask me about it." : `${stats.due_this_week} things due in the next 7 days. Ask me about any of them.` }, 8000);
        else say({ text: `Hey${firstName ? ` ${firstName}` : ""}! Nothing due this week. Enjoy it.` }, 6000);
      } catch {
        say({ text: "Hey! Click me if you have a question." }, 5000);
      }
    }, 1500);
    return () => clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, hidden]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [msgs, busy]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  // ---------- dragging ----------
  function onPointerDown(e: React.PointerEvent) {
    if (e.button !== 0) return;
    const r = ref.current!.getBoundingClientRect();
    drag.current = { dx: e.clientX - r.left, dy: e.clientY - r.top, sx: e.clientX, sy: e.clientY, moved: false };
    (e.target as HTMLElement).setPointerCapture(e.pointerId);
  }
  function onPointerMove(e: React.PointerEvent) {
    const d = drag.current;
    if (!d) return;
    if (!d.moved && Math.hypot(e.clientX - d.sx, e.clientY - d.sy) < 5) return;
    if (!d.moved) {
      d.moved = true;
      setDragging(true);
      setWalking(false);
      setMoveMs(0);
      setBubble(null);
    }
    const x = Math.min(Math.max(e.clientX - d.dx, 4), window.innerWidth - size - 4);
    const y = Math.min(Math.max(window.innerHeight - (e.clientY - d.dy) - size, 4), window.innerHeight - size - 4);
    setFacing(e.movementX > 0 ? 1 : e.movementX < 0 ? -1 : facing);
    setPos({ x, y });
  }
  function onPointerUp() {
    const d = drag.current;
    drag.current = null;
    if (!d?.moved) return;
    justDragged.current = true;
    setDragging(false);
    // close to the bottom? land on the floor
    setPos((p) => {
      const landed = p.y < floor + 48 ? { ...p, y: floor } : p;
      store("buddy:pos", JSON.stringify(landed));
      return landed;
    });
    hop();
  }
  function onClick() {
    if (justDragged.current) {
      justDragged.current = false; // the click that ends a drag isn't a click
      return;
    }
    lastActive.current = Date.now();
    setSleeping(false);
    setBubble(null);
    setOpen((o) => !o);
    if (msgs.length === 0)
      setMsgs([{ role: "assistant", text: `Hi${firstName ? ` ${firstName}` : ""}! Ask me about your deadlines, exams or workload.` }]);
  }

  async function ask(q: string) {
    if (!q.trim() || busy) return;
    setInput("");
    const history = recentHistory(msgs.slice(1)); // skip Paige's greeting
    setMsgs((m) => [...m, { role: "user", text: q }]);
    setBusy(true);
    try {
      const r = await api<AskResult>("/api/assistant/ask", { method: "POST", json: { question: q, history } });
      setMsgs((m) => [...m, { role: "assistant", text: r.answer, method: r.method, verified: r.verified }]);
      setTalking(true);
      later(() => setTalking(false), 1600);
    } catch (e) {
      setMsgs((m) => [...m, { role: "assistant", text: `I couldn't get an answer: ${(e as Error).message}` }]);
    } finally {
      setBusy(false);
    }
  }

  function hide() {
    setOpen(false);
    setHidden(true);
    store("buddy:hidden", "1");
  }
  function unhide() {
    setHidden(false);
    store("buddy:hidden", null);
    hop();
    say({ text: "I'm back!" }, 2000);
  }

  if (!ready) return null;

  if (hidden) {
    return (
      <button
        onClick={unhide}
        className="fixed bottom-3 right-3 z-30 flex items-center gap-1.5 rounded-full border border-rule bg-white py-1 pl-1 pr-3 text-xs font-semibold text-ink-soft shadow-lift hover:text-ink print:hidden"
        aria-label="Bring Paige back"
      >
        <Mascot className="h-7 w-7" mood="sleepy" /> Paige
      </button>
    );
  }

  const mood: BuddyMood = busy ? "thinking" : dragging ? "excited" : (tempMood ?? (reading ? "reading" : sleeping ? "sleepy" : "happy"));
  const right = pos.x + size / 2 > window.innerWidth / 2; // which side the bubble/panel opens to
  const panelW = Math.min(360, window.innerWidth - 24);
  const panelStyle: React.CSSProperties = {
    bottom: Math.min(pos.y + size + 10, window.innerHeight - 200),
    width: panelW,
    ...(right ? { right: Math.max(12, window.innerWidth - pos.x - size) } : { left: Math.max(12, pos.x) }),
  };

  return (
    <>
      {open && (
        <div
          role="dialog"
          aria-label="Chat with Paige"
          className="buddy-pop-in fixed z-40 flex max-h-[min(32rem,70vh)] flex-col overflow-hidden rounded-xl border border-rule bg-white shadow-pop print:hidden"
          style={panelStyle}
        >
          <div className="flex items-center gap-2 border-b border-rule px-3 py-2">
            <div className="min-w-0 flex-1">
              <div className="font-display text-xl font-extrabold leading-none">Paige</div>
              <div className="text-[11px] text-ink-soft">Knows every deadline you&apos;ve confirmed</div>
            </div>
            <Link href="/assistant" onClick={() => setOpen(false)} className="btn-ghost p-1.5" title="Open the full chat" aria-label="Open the full chat">
              <Maximize2 className="h-4 w-4" />
            </Link>
            <button onClick={hide} className="btn-ghost p-1.5" title="Hide Paige" aria-label="Hide Paige">
              <EyeOff className="h-4 w-4" />
            </button>
            <button onClick={() => setOpen(false)} className="btn-ghost p-1.5" aria-label="Close chat">
              <X className="h-4 w-4" />
            </button>
          </div>
          <div className="flex-1 space-y-3 overflow-y-auto px-3 py-3 text-sm" aria-live="polite">
            {msgs.map((m, i) =>
              m.role === "user" ? (
                <div key={i} className="ml-auto w-fit max-w-[85%] rounded-xl rounded-br-sm bg-brand-600 px-3 py-2 text-white">
                  {m.text}
                </div>
              ) : (
                <div key={i} className="w-fit max-w-[92%] rounded-xl rounded-bl-sm bg-paper px-3 py-2">
                  <Markdown text={m.text} />
                  {m.method && (
                    <div className="mt-1 text-[10px] text-ink-faint">{answerSource(m.method, m.verified ?? false)}</div>
                  )}
                </div>
              ),
            )}
            {busy && (
              <div className="flex w-fit gap-1 rounded-xl rounded-bl-sm bg-paper px-3 py-3" aria-label="Thinking">
                {[0, 1, 2].map((d) => (
                  <span key={d} className="h-1.5 w-1.5 animate-bounce rounded-full bg-ink-faint" style={{ animationDelay: `${d * 120}ms` }} />
                ))}
              </div>
            )}
            <div ref={endRef} />
          </div>
          {msgs.length <= 1 && (
            <div className="flex flex-wrap gap-1.5 px-3 pb-2">
              {QUICK.map((s) => (
                <button key={s} onClick={() => ask(s)} className="rounded-full border border-rule px-2.5 py-1 text-xs font-medium text-ink-soft hover:border-ink-faint hover:text-ink">
                  {s}
                </button>
              ))}
            </div>
          )}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              ask(input);
            }}
            className="m-2 mt-0 flex items-center gap-2 rounded-lg border border-rule p-1 pl-3 focus-within:border-brand-500 focus-within:ring-4 focus-within:ring-brand-100"
          >
            <input
              autoFocus
              className="min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-ink-faint"
              placeholder="Ask Paige"
              aria-label="Your question"
              value={input}
              onChange={(e) => setInput(e.target.value)}
            />
            <button className="btn-primary h-8 w-8 p-0" disabled={busy || !input.trim()} aria-label="Send">
              <ArrowUp className="h-4 w-4" strokeWidth={2.5} />
            </button>
          </form>
        </div>
      )}

      <div
        ref={ref}
        className="fixed z-30 select-none print:hidden"
        style={{
          left: pos.x,
          bottom: pos.y,
          width: size,
          height: size,
          transition: dragging ? "none" : moveMs ? `left ${moveMs}ms linear` : "left 250ms ease, bottom 300ms cubic-bezier(.3,1.4,.5,1)",
        }}
      >
        {bubble && !open && (
          <div
            className={`buddy-pop-in absolute bottom-[calc(100%+6px)] w-max max-w-[15rem] rounded-xl border border-rule bg-white px-3 py-2 text-sm shadow-lift ${
              right ? "right-0" : "left-0"
            }`}
            onPointerEnter={() => setHover(true)}
            onPointerLeave={() => setHover(false)}
            role="status"
          >
            <button onClick={() => setBubble(null)} className="float-right -mr-1 -mt-0.5 ml-2 text-ink-faint hover:text-ink" aria-label="Dismiss">
              <X className="h-3.5 w-3.5" />
            </button>
            {bubble.text}
            {bubble.href && (
              <Link href={bubble.href} onClick={() => setBubble(null)} className="link mt-1 block text-[13px]">
                {bubble.cta ?? "Show me"}
              </Link>
            )}
            <span className={`absolute -bottom-[6px] h-3 w-3 rotate-45 border-b border-r border-rule bg-white ${right ? "right-7" : "left-7"}`} />
          </div>
        )}

        <button
          type="button"
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerUp}
          onClick={onClick}
          onPointerEnter={() => {
            setHover(true);
            if (!walking && !dragging && !open) setLook({ x: 0, y: -0.6 });
          }}
          onPointerLeave={() => setHover(false)}
          aria-label="Paige, your assistant. Click to ask about your deadlines."
          aria-expanded={open}
          className={`h-full w-full touch-none rounded-full focus-visible:outline-offset-4 ${dragging ? "cursor-grabbing" : "cursor-grab"}`}
        >
          {/* shadow on the "ground" */}
          <span
            className="absolute bottom-0 left-1/2 h-2 -translate-x-1/2 rounded-full bg-ink/15 blur-[2px] transition-all"
            style={{ width: pos.y <= floor + 4 ? size * 0.5 : size * 0.3 }}
          />
          <div key={hopKey} className={hopKey ? "buddy-hop h-full w-full" : "h-full w-full"}>
            <div className="h-full w-full transition-transform duration-200" style={{ transform: `scaleX(${facing === 1 ? -1 : 1})` }}>
              <Mascot className="h-full w-full" animated mood={mood} walking={walking} talking={talking} look={{ x: look.x * (facing === 1 ? -1 : 1), y: look.y }} />
            </div>
          </div>
        </button>
      </div>
    </>
  );
}
