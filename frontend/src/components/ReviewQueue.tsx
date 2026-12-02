"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, Check, HelpCircle, Pencil, X } from "lucide-react";
import { api } from "@/lib/api";

export interface ReviewItem {
  id: number;
  course_id: number;
  event_id: number | null;
  kind: "course" | "category" | "policy" | "event" | "anomaly";
  field: string;
  label: string;
  value: string;
  confidence: number;
  status: "pending" | "confirmed" | "edited" | "removed";
  message: string;
  removable: boolean;
}

const INPUT_TYPE: Record<string, string> = { date: "date", time: "time" };

function Row({ item, onDone }: { item: ReviewItem; onDone: () => void }) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(item.value);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function act(action: "confirm" | "edit" | "remove") {
    setBusy(true);
    setError(null);
    try {
      await api(`/api/review/${item.id}`, { method: "POST", json: { action, value: action === "edit" ? value : null } });
      onDone();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  if (item.kind === "anomaly") {
    return (
      <li className="flex items-start gap-3 py-3">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-redpen" />
        <span className="min-w-0 flex-1 text-sm">{item.message}</span>
        {["weights_sum", "missing_weight", "duplicate_category"].includes(item.field) && (
          <Link href={`/courses/${item.course_id}`} className="btn-secondary py-1 text-xs">
            Fix weights
          </Link>
        )}
        <button className="btn-ghost py-1 text-xs" onClick={() => act("confirm")} disabled={busy}>
          Got it
        </button>
      </li>
    );
  }

  const inputType = item.kind === "event" ? INPUT_TYPE[item.field] ?? "text" : "text";
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <HelpCircle className="h-4 w-4 shrink-0 text-hi-deep" />
        <div className="min-w-0 flex-1">
          <div className="text-xs text-ink-soft">{item.label}</div>
          {editing ? (
            <input
              autoFocus
              type={inputType}
              className="input mt-1 py-1.5"
              value={value}
              onChange={(e) => setValue(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && act("edit")}
              aria-label={item.label}
            />
          ) : (
            <div className="truncate font-semibold">{item.value || <span className="font-normal italic text-ink-faint">empty</span>}</div>
          )}
        </div>
        <span className="rounded-md bg-hi-soft px-1.5 py-0.5 text-[11px] font-semibold text-[#7A6300]" title="How sure the AI was">
          {Math.round(item.confidence * 100)}% sure
        </span>
        <div className="flex gap-1">
          {editing ? (
            <>
              <button className="btn-primary py-1 text-xs" onClick={() => act("edit")} disabled={busy}>
                Save
              </button>
              <button className="btn-ghost py-1 text-xs" onClick={() => setEditing(false)} disabled={busy}>
                Cancel
              </button>
            </>
          ) : (
            <>
              <button className="btn-secondary py-1 text-xs" onClick={() => act("confirm")} disabled={busy}>
                <Check className="h-3.5 w-3.5" /> Looks right
              </button>
              <button className="btn-ghost py-1 text-xs" onClick={() => setEditing(true)} disabled={busy}>
                <Pencil className="h-3.5 w-3.5" /> Fix
              </button>
              {item.removable && (
                <button className="btn-ghost py-1 text-xs text-redpen hover:bg-redpen-soft" onClick={() => act("remove")} disabled={busy} title="It's wrong: clear it">
                  <X className="h-3.5 w-3.5" /> Remove
                </button>
              )}
            </>
          )}
        </div>
      </div>
      {error && <p className="mt-1 pl-7 text-xs text-redpen">{error}</p>}
    </li>
  );
}

/** Low-confidence values and anomalies from a syllabus, for the student to confirm, fix or remove. */
export default function ReviewQueue({ syllabusId, onChange }: { syllabusId: number; onChange?: (item: ReviewItem) => void }) {
  const [items, setItems] = useState<ReviewItem[] | null>(null);

  const load = useCallback(() => {
    api<{ items: ReviewItem[] }>(`/api/syllabi/${syllabusId}/review`)
      .then((r) => setItems(r.items))
      .catch(() => setItems([]));
  }, [syllabusId]);

  useEffect(() => {
    load();
  }, [load]);

  const pending = (items ?? []).filter((i) => i.status === "pending");
  if (!items || pending.length === 0) return null;
  const anomalies = pending.filter((i) => i.kind === "anomaly");
  const fields = pending.filter((i) => i.kind !== "anomaly");

  return (
    <section className="rounded-xl border border-hi-deep/50 bg-white">
      <div className="flex items-baseline justify-between border-b border-rule-soft px-4 py-3">
        <h2 className="h2">
          Please check {pending.length} thing{pending.length === 1 ? "" : "s"}
        </h2>
        <span className="text-xs text-ink-soft">
          {fields.length === 0 ? "Something in the syllabus looks off" : anomalies.length === 0 ? "The AI wasn't sure about these" : "Unsure values and things that look off"}
        </span>
      </div>
      <ul className="divide-y divide-rule-soft px-4">
        {[...anomalies, ...fields].map((i) => (
          <Row
            key={i.id}
            item={i}
            onDone={() => {
              load();
              onChange?.(i);
            }}
          />
        ))}
      </ul>
    </section>
  );
}
