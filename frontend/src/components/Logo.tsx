import Link from "next/link";

/** Wordmark: a highlighter-yellow tab with a folded page corner, next to the name. */
export function LogoMark({ className = "h-8 w-8" }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={className} aria-hidden>
      <path d="M6 3h14l7 7v17a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z" fill="#18203A" />
      <path d="M20 3v5a2 2 0 0 0 2 2h5" fill="#5B6478" />
      <rect x="8" y="14" width="15" height="4.5" rx="1" fill="#FFE14D" />
      <rect x="8" y="21.5" width="10" height="2" rx="1" fill="#8A92A6" />
      <rect x="8" y="9.5" width="8" height="2" rx="1" fill="#8A92A6" />
    </svg>
  );
}

export default function Logo({ href = "/", size = "md" }: { href?: string; size?: "md" | "lg" }) {
  return (
    <Link href={href} className="group inline-flex items-center gap-2.5 rounded-lg">
      <LogoMark className={size === "lg" ? "h-10 w-10" : "h-8 w-8"} />
      <span className={`font-display font-extrabold leading-none tracking-tight text-ink ${size === "lg" ? "text-[1.7rem]" : "text-[1.4rem]"}`}>
        Syllabus Planner
      </span>
    </Link>
  );
}
