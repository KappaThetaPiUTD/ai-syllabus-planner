"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { CalendarCheck, CalendarClock, Gauge, GitCompareArrows, LayoutDashboard, Library, LogOut, Menu, Upload, X } from "lucide-react";
import { useAuth } from "./AuthProvider";
import Logo, { LogoMark } from "./Logo";
import TimePrompt from "./TimePrompt";

// Deadlines, Calendar and the full assistant chat are reached from the dashboard and from Paige,
// so they aren't repeated here.
const NAV = [
  { href: "/dashboard", label: "Dashboard", Icon: LayoutDashboard },
  { href: "/plan", label: "Study plan", Icon: CalendarClock },
  { href: "/courses", label: "Courses", Icon: Library },
  { href: "/upload", label: "Upload syllabus", Icon: Upload },
  { href: "/changes", label: "Changes to check", Icon: GitCompareArrows },
  { href: "/settings", label: "Calendar sync", Icon: CalendarCheck },
];

function initials(s: string) {
  return (
    s
      .split(/[\s@.]+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((p) => p[0]?.toUpperCase())
      .join("") || "?"
  );
}

/** Layout for logged-in pages: sidebar navigation + auth guard. */
export default function AppShell({ children }: { children: React.ReactNode }) {
  const { user, loading, logout } = useAuth();
  const router = useRouter();
  const pathname = usePathname();
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  if (loading || !user) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <LogoMark className="h-10 w-10 animate-pulse" />
      </div>
    );
  }

  return (
    <div className="min-h-screen lg:flex">
      <aside
        className={`fixed inset-y-0 left-0 z-40 flex w-[17rem] print:hidden flex-col border-r border-rule bg-paper px-4 py-5 transition-transform duration-200 lg:sticky lg:top-0 lg:h-screen lg:translate-x-0 ${
          open ? "translate-x-0 shadow-pop" : "-translate-x-full"
        }`}
      >
        <div className="mb-8 flex items-center justify-between px-2">
          <Logo href="/dashboard" />
          <button className="btn-ghost px-2 lg:hidden" onClick={() => setOpen(false)} aria-label="Close menu">
            <X className="h-5 w-5" />
          </button>
        </div>
        <nav className="space-y-0.5" aria-label="Main">
          {(user.is_admin ? [...NAV, { href: "/admin", label: "Accuracy", Icon: Gauge }] : NAV).map(({ href, label, Icon }) => {
            const active =
              pathname === href ||
              (href !== "/dashboard" && pathname.startsWith(href)) ||
              (href === "/upload" && pathname.startsWith("/review")) ||
              (href === "/dashboard" && ["/events", "/calendar", "/assistant"].some((p) => pathname.startsWith(p)));
            return (
              <Link
                key={href}
                href={href}
                onClick={() => setOpen(false)}
                aria-current={active ? "page" : undefined}
                className={`group flex items-center gap-3 rounded-lg px-3 py-2 text-[15px] transition-colors ${
                  active ? "font-bold text-ink" : "font-medium text-ink-soft hover:bg-rule-soft hover:text-ink"
                }`}
              >
                <Icon className={`h-[18px] w-[18px] shrink-0 ${active ? "text-ink" : "text-ink-faint group-hover:text-ink-soft"}`} strokeWidth={active ? 2.4 : 2} />
                <span className={active ? "hl" : ""}>{label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="mt-auto flex items-center gap-3 rounded-xl border border-rule bg-white p-2.5">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-ink text-xs font-bold text-hi">{initials(user.name || user.email)}</span>
          <div className="min-w-0 flex-1">
            <div className="truncate text-sm font-bold">{user.name || "Student"}</div>
            <div className="truncate text-xs text-ink-soft">{user.email}</div>
          </div>
          <button onClick={logout} className="btn-ghost px-2" title="Log out" aria-label="Log out">
            <LogOut className="h-4 w-4" />
          </button>
        </div>
      </aside>
      {open && <div className="fixed inset-0 z-30 animate-fade bg-ink/30 lg:hidden" onClick={() => setOpen(false)} />}

      <div className="min-w-0 flex-1">
        <header className="sticky top-0 z-20 flex items-center gap-2 print:hidden border-b border-rule bg-paper/90 px-4 py-3 backdrop-blur lg:hidden">
          <button className="btn-ghost px-2" onClick={() => setOpen(true)} aria-label="Open menu">
            <Menu className="h-5 w-5" />
          </button>
          <Logo href="/dashboard" />
        </header>
        <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6 lg:px-10 lg:py-10">{children}</main>
        <TimePrompt />
      </div>
    </div>
  );
}
