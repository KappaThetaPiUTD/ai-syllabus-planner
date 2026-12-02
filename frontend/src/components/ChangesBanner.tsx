"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowRight, GitCompareArrows } from "lucide-react";
import { api, type ProposedChange } from "@/lib/api";

/** Dashboard banner when Canvas or an announcement proposed changes to check. */
export default function ChangesBanner() {
  const [n, setN] = useState(0);
  useEffect(() => {
    api<{ changes: ProposedChange[] }>("/api/changes")
      .then((r) => setN(r.changes.length))
      .catch(() => setN(0));
  }, []);
  if (!n) return null;
  return (
    <Link href="/changes" className="group flex items-center gap-3 rounded-lg border border-hi-deep/40 bg-hi-soft px-4 py-3 text-sm font-semibold text-[#5C4A00]">
      <GitCompareArrows className="h-5 w-5 shrink-0" />
      <span className="flex-1">
        {n} change{n === 1 ? "" : "s"} to your deadlines to check.
      </span>
      <span className="inline-flex items-center gap-1">
        Check {n === 1 ? "it" : "them"} <ArrowRight className="h-4 w-4 transition-transform group-hover:translate-x-0.5" />
      </span>
    </Link>
  );
}
