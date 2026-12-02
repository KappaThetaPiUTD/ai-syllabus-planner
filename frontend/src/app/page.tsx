import Link from "next/link";
import { Check } from "lucide-react";
import PublicNav from "@/components/PublicNav";
import { DateTile, TypeBadge } from "@/components/ui";
import type { EventType } from "@/lib/api";

// The hero shows a syllabus page being highlighted, then the deadlines it produced.
// One orchestrated sequence: each date gets swiped, then its row lands in the list.
const LINES: { before: string; mark: string; after: string }[] = [
  { before: "Homework 3 on linked lists is due ", mark: "Sept 29", after: " at 11:59 pm on eLearning." },
  { before: "Exam 1 is ", mark: "October 8", after: " in class and covers Chapters 1 through 5 (20%)." },
  { before: "Read Chapter 6, Hash Tables, before class on ", mark: "Oct 13", after: "." },
  { before: "The final project is due ", mark: "November 20", after: ". Teams of three." },
];

const FOUND: { date: string; title: string; type: EventType }[] = [
  { date: "2026-09-29", title: "Homework 3", type: "homework" },
  { date: "2026-10-08", title: "Exam 1, Ch. 1–5", type: "exam" },
  { date: "2026-10-13", title: "Read Chapter 6", type: "reading" },
  { date: "2026-11-20", title: "Final project", type: "project" },
];

const STEPS = [
  ["Upload the PDF", "Drop in the syllabus your professor posted. Scanned copies work too."],
  ["AI marks every date", "Exams, quizzes, homework, projects and readings, each with the line it came from."],
  ["You check the list", "Fix a date, delete a false alarm, add what it missed. Nothing counts until you confirm."],
  ["It lands on your calendar", "See every class on one calendar here, or send it to Google Calendar."],
];

const D = 0.35; // seconds between highlighter swipes

export default function Home() {
  return (
    <div className="overflow-x-hidden">
      <PublicNav />

      <section className="mx-auto grid max-w-6xl items-center gap-14 px-4 pb-24 pt-10 sm:px-6 lg:grid-cols-[1.05fr_1fr] lg:pt-16">
        <div>
          <h1 className="font-display text-[3.4rem] font-black leading-[0.92] tracking-[-0.01em] text-ink sm:text-[4.6rem] lg:text-[5.4rem]">
            Every date in your syllabus, on one calendar.
          </h1>
          <p className="mt-6 max-w-lg text-lg leading-relaxed text-ink-soft">
            Upload a syllabus and AI pulls out the exams, quizzes, homework and readings with their dates. You check the list, then send it
            to Google Calendar.
          </p>
          <div className="mt-9 flex flex-wrap items-center gap-3">
            <Link href="/signup" className="btn-primary px-6 py-3 text-base">
              Get started free
            </Link>
            <a href="#how-it-works" className="btn-ghost px-4 py-3 text-base">
              See how it works
            </a>
          </div>
        </div>

        {/* Syllabus page + extracted list */}
        <div className="relative mx-auto w-full max-w-[34rem]">
          <div className="relative rotate-[-1.5deg] rounded-xl border border-rule bg-white p-6 shadow-lift sm:p-8">
            <div className="flex items-baseline justify-between border-b border-rule pb-3">
              <div className="font-display text-xl font-extrabold">CS 3345 Data Structures</div>
              <div className="text-xs text-ink-faint">Fall 2026, p. 4</div>
            </div>
            <div className="mt-4 text-[13px] font-bold text-ink">Course schedule</div>
            <div className="mt-2 space-y-2.5 text-[14px] leading-relaxed text-ink-soft">
              {LINES.map((l, i) => (
                <p key={i}>
                  {l.before}
                  <mark className="hl hl-draw bg-transparent font-semibold text-ink" style={{ animationDelay: `${0.5 + i * D}s` }}>
                    {l.mark}
                  </mark>
                  {l.after}
                </p>
              ))}
              <p className="text-ink-faint">Office hours are Tuesdays 2–4 pm in ECSS 3.405.</p>
            </div>
          </div>

          <div className="relative -mt-6 ml-6 rounded-xl bg-ink p-4 text-white shadow-pop sm:ml-16 sm:-mt-10">
            <div className="mb-2 flex items-center gap-2 px-1 text-sm font-semibold text-white/80">
              <Check className="h-4 w-4 text-hi" strokeWidth={3} />
              Found 4 deadlines
            </div>
            <ul className="space-y-1.5">
              {FOUND.map((f, i) => (
                <li
                  key={f.title}
                  className="rise flex items-center gap-3 rounded-xl bg-white px-3 py-2 text-ink"
                  style={{ animationDelay: `${0.5 + LINES.length * D + 0.15 + i * 0.12}s` }}
                >
                  <DateTile date={f.date} tone={f.type === "exam" ? "urgent" : "default"} />
                  <span className="min-w-0 flex-1 truncate font-semibold">{f.title}</span>
                  <TypeBadge type={f.type} />
                </li>
              ))}
            </ul>
          </div>
        </div>
      </section>

      <section id="how-it-works" className="scroll-mt-6 border-y border-rule bg-white">
        <div className="mx-auto max-w-6xl px-4 py-20 sm:px-6">
          <h2 className="font-display text-5xl font-extrabold leading-none">How it works</h2>
          <ol className="mt-12 grid gap-10 sm:grid-cols-2 lg:grid-cols-4 lg:gap-8">
            {STEPS.map(([title, text], i) => (
              <li key={title} className="relative">
                <div className="flex items-center gap-3">
                  <span className="font-display text-5xl font-black leading-none text-ink">{i + 1}</span>
                  {i < STEPS.length - 1 && <span className="hidden h-px flex-1 bg-rule lg:block" />}
                </div>
                <h3 className="mt-4 text-lg font-bold">{title}</h3>
                <p className="mt-1.5 leading-relaxed text-ink-soft">{text}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      <section className="mx-auto max-w-6xl px-4 py-20 sm:px-6">
        <div className="grid gap-12 border-b border-rule pb-16 md:grid-cols-2 md:items-center">
          <div>
            <h2 className="font-display text-4xl font-extrabold leading-none">Ask about your week</h2>
            <p className="mt-3 max-w-md text-lg leading-relaxed text-ink-soft">
              Type a question the way you&apos;d text a friend. The answer comes from your own deadlines, not the internet.
            </p>
          </div>
          <div className="space-y-2 text-[15px]">
            <div className="ml-auto w-fit rounded-xl rounded-br-sm bg-brand-600 px-4 py-2 text-white">When is my next exam?</div>
            <div className="w-fit max-w-[90%] rounded-xl rounded-bl-sm border border-rule bg-white px-4 py-2.5">
              <b>CS 3345 Exam 1</b> is Thursday, October 8. It covers Chapters 1 through 5 and is worth 20%.
            </div>
          </div>
        </div>

        <div className="grid gap-12 pt-16 md:grid-cols-2 md:items-center">
          <div className="md:order-2">
            <h2 className="font-display text-4xl font-extrabold leading-none">Lands in the calendar you use</h2>
            <p className="mt-3 max-w-md text-lg leading-relaxed text-ink-soft">
              Confirmed deadlines go to Google Calendar, Apple Calendar or Outlook, with a reminder the day before. Already on Canvas? Import those assignments too.
            </p>
          </div>
          <div className="grid grid-cols-7 gap-1 rounded-xl border border-rule bg-white p-3 text-center text-xs">
            {["M", "T", "W", "T", "F", "S", "S"].map((d, i) => (
              <div key={i} className="pb-1 font-bold text-ink-soft">
                {d}
              </div>
            ))}
            {Array.from({ length: 21 }, (_, i) => {
              const day = i + 5;
              const ev = day === 8 ? ["#D93A2B", "Exam 1"] : day === 13 ? ["#1F8A5B", "Ch. 6"] : day === 20 ? ["#2440C9", "HW 4"] : null;
              return (
                <div key={i} className="flex min-h-[3.25rem] flex-col items-start rounded-md p-1 text-left">
                  <span className={`font-display text-sm font-bold ${ev ? "text-ink" : "text-ink-faint"}`}>{day}</span>
                  {ev && (
                    <span className="mt-0.5 w-full truncate rounded-sm px-1 text-[10px] font-semibold text-white" style={{ background: ev[0] }}>
                      {ev[1]}
                    </span>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-6xl px-4 pb-20 sm:px-6">
        <div className="flex flex-col items-start justify-between gap-5 border-t-4 border-ink pt-8 sm:flex-row sm:items-center">
          <h2 className="font-display text-4xl font-extrabold leading-none">Start the semester knowing every due date.</h2>
          <Link href="/signup" className="btn-primary shrink-0 px-6 py-3 text-base">
            Create a free account
          </Link>
        </div>
      </section>

      <footer className="border-t border-rule py-8 text-center text-sm text-ink-soft">AI Syllabus Planner, a student team project</footer>
    </div>
  );
}
