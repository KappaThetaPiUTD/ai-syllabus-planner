"use client";

import { useEffect } from "react";
import {
  AlertCircle,
  BookOpen,
  FileText,
  FlaskConical,
  Hammer,
  HelpCircle,
  Mic,
  PenLine,
  Pin,
  X,
  type LucideIcon,
} from "lucide-react";
import { type EventType } from "@/lib/api";

/** One colour per deadline type. `hex` drives dots/bars, the classes drive pills and calendar chips. */
export const TYPE_STYLES: Record<EventType, { hex: string; bg: string; text: string; Icon: LucideIcon }> = {
  exam: { hex: "#D93A2B", bg: "bg-[#FCE9E6]", text: "text-[#A82A1E]", Icon: PenLine },
  quiz: { hex: "#E0791A", bg: "bg-[#FDF0E2]", text: "text-[#A8560C]", Icon: HelpCircle },
  homework: { hex: "#2440C9", bg: "bg-[#EEF1FC]", text: "text-[#1C33A3]", Icon: FileText },
  project: { hex: "#7A3FD1", bg: "bg-[#F3ECFC]", text: "text-[#5E2EAA]", Icon: Hammer },
  reading: { hex: "#1F8A5B", bg: "bg-[#E6F4EC]", text: "text-[#166B46]", Icon: BookOpen },
  lab: { hex: "#0E8A9A", bg: "bg-[#E2F4F6]", text: "text-[#0A6B78]", Icon: FlaskConical },
  presentation: { hex: "#C2307A", bg: "bg-[#FBE8F1]", text: "text-[#9A245F]", Icon: Mic },
  other: { hex: "#5B6478", bg: "bg-[#EBEEF3]", text: "text-[#3F4659]", Icon: Pin },
};

export function TypeBadge({ type }: { type: EventType }) {
  const s = TYPE_STYLES[type] ?? TYPE_STYLES.other;
  return (
    <span className={`inline-flex shrink-0 items-center gap-1 rounded-md px-1.5 py-0.5 text-xs font-semibold capitalize ${s.bg} ${s.text}`}>
      <s.Icon className="h-3 w-3" strokeWidth={2.5} aria-hidden />
      {type}
    </span>
  );
}

export function CourseChip({ code, color }: { code: string; color: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-xs font-bold text-ink">
      <span className="h-2.5 w-2.5 rounded-[3px]" style={{ background: color }} />
      {code}
    </span>
  );
}

export function ConfidenceBadge({ value }: { value: number }) {
  const pct = Math.round(value * 100);
  const [label, style] =
    value >= 0.85
      ? ["Looks right", "bg-[#E6F4EC] text-[#166B46]"]
      : value >= 0.6
        ? ["Double-check", "bg-hi-soft text-[#7A6300]"]
        : ["Unsure", "bg-redpen-soft text-[#A82A1E]"];
  return (
    <span title={`AI confidence ${pct}%`} className={`inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-xs font-semibold ${style}`}>
      {label}
      <span className="tabular opacity-70">{pct}%</span>
    </span>
  );
}

export function ErrorBox({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <div role="alert" className="flex gap-2.5 rounded-xl border border-redpen/25 bg-redpen-soft px-4 py-3 text-sm text-[#8F2419]">
      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
      <span className="whitespace-pre-line">{message}</span>
    </div>
  );
}

export function Notice({ children }: { children: React.ReactNode }) {
  return <div className="rounded-xl border border-[#1F8A5B]/25 bg-[#E6F4EC] px-4 py-3 text-sm text-[#166B46]">{children}</div>;
}

export function Empty({ title, children, icon: Icon = FileText }: { title: string; children?: React.ReactNode; icon?: LucideIcon }) {
  return (
    <div className="rounded-xl border border-dashed border-rule bg-white/60 px-6 py-12 text-center">
      <Icon className="mx-auto h-8 w-8 text-ink-faint" strokeWidth={1.5} aria-hidden />
      <div className="mt-3 font-bold text-ink">{title}</div>
      {children && <div className="mx-auto mt-1 max-w-sm text-sm text-ink-soft">{children}</div>}
    </div>
  );
}

/** Page title row used on every logged-in page. */
export function PageHeader({ title, sub, children }: { title: React.ReactNode; sub?: React.ReactNode; children?: React.ReactNode }) {
  return (
    <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        <h1 className="h1">{title}</h1>
        {sub && <p className="mt-2 max-w-2xl text-[15px] text-ink-soft">{sub}</p>}
      </div>
      {children && <div className="flex flex-wrap gap-2">{children}</div>}
    </div>
  );
}

/** Big condensed date block: the visual signature of the app. */
export function DateTile({ date, tone = "default" }: { date: string; tone?: "default" | "urgent" | "muted" }) {
  const [y, m, d] = date.split("-").map(Number);
  const dt = new Date(y, m - 1, d);
  const color = tone === "urgent" ? "text-redpen" : tone === "muted" ? "text-ink-faint" : "text-ink";
  return (
    <div className="w-12 shrink-0 text-center leading-none">
      <div className="text-[11px] font-bold text-ink-soft">{dt.toLocaleDateString(undefined, { month: "short" })}</div>
      <div className={`tabular font-display text-[2rem] font-extrabold ${color}`}>{d}</div>
      <div className="text-[11px] text-ink-faint">{dt.toLocaleDateString(undefined, { weekday: "short" })}</div>
    </div>
  );
}

export function Modal({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: string; children: React.ReactNode }) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex animate-fade items-end justify-center bg-ink/40 p-0 backdrop-blur-[2px] sm:items-center sm:p-4" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className="max-h-[92vh] w-full max-w-lg animate-pop overflow-y-auto rounded-t-2xl bg-white p-6 shadow-pop sm:rounded-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-5 flex items-start justify-between gap-4">
          <h2 className="font-display text-2xl font-extrabold leading-tight">{title}</h2>
          <button onClick={onClose} className="btn-ghost -mr-2 -mt-1 px-2" aria-label="Close">
            <X className="h-5 w-5" />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}
