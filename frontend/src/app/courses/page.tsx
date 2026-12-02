"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import CourseForm from "@/components/CourseForm";
import RemoveCourseDialog from "@/components/RemoveCourseDialog";
import { useAuth } from "@/components/AuthProvider";
import { Library, MapPin, Plus, School, Trash2, User } from "lucide-react";
import { Empty, ErrorBox, Modal, PageHeader } from "@/components/ui";
import { api, type Course } from "@/lib/api";

export default function CoursesPage() {
  const [courses, setCourses] = useState<Course[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [welcome, setWelcome] = useState(false);
  const [removing, setRemoving] = useState<Course | null>(null);
  const { user } = useAuth();

  async function load() {
    try {
      setCourses(await api<Course[]>("/api/courses"));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  useEffect(() => {
    load();
    if (new URLSearchParams(window.location.search).get("welcome")) {
      setWelcome(true);
      setAdding(true);
    }
  }, []);

  // Students taking classes at more than one college see them grouped by school.
  const groups = Object.entries(
    (courses ?? []).reduce<Record<string, Course[]>>((acc, c) => {
      (acc[c.school.trim()] ||= []).push(c);
      return acc;
    }, {}),
  ).sort(([a], [b]) => (a === "" ? 1 : b === "" ? -1 : a.localeCompare(b)));

  return (
    <AppShell>
      <PageHeader title="Courses" sub="Add each class you're taking, then upload its syllabus.">
        <button className="btn-primary" onClick={() => setAdding(true)}>
          <Plus className="h-4 w-4" /> Add course
        </button>
      </PageHeader>
      <ErrorBox message={error} />

      {courses && courses.length === 0 && (
        <Empty title="No courses yet" icon={Library}>
          <Link href="/upload" className="link">Upload a syllabus</Link> and the course is set up for you, or add one by hand.
        </Empty>
      )}

      <div className="space-y-10">
      {groups.map(([school, list], gi) => (
      <section key={school || "none"}>
        {groups.length > 1 && (
          <h2 className="mb-3 flex items-center gap-2 font-display text-2xl font-extrabold">
            <School className="h-5 w-5 text-ink-faint" /> {school || "No school set"}
          </h2>
        )}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {list.map((c) => (
          <Link
            key={c.id}
            href={`/courses/${c.id}`}
            className="group relative flex flex-col overflow-hidden rounded-xl border border-rule bg-white transition hover:-translate-y-0.5 hover:shadow-lift"
          >
            <div className="h-2" style={{ background: c.color }} />
            <div className="flex flex-1 flex-col p-5">
              <button
                type="button"
                title={`Remove ${c.code}`}
                aria-label={`Remove ${c.code}`}
                onClick={(e) => {
                  e.preventDefault(); // don't open the course
                  e.stopPropagation();
                  setRemoving(c);
                }}
                className="absolute right-3 top-5 rounded-md p-1.5 text-ink-faint opacity-0 transition hover:bg-redpen-soft hover:text-redpen focus:opacity-100 group-hover:opacity-100"
              >
                <Trash2 className="h-4 w-4" />
              </button>
              <div className="pr-8 font-display text-3xl font-extrabold leading-none">{c.code}</div>
              <div className="mt-1.5 truncate text-[15px] text-ink-soft">
                {c.auto_created ? "Setting up from its syllabus…" : c.name || "Name fills in from the syllabus"}
              </div>
              {(c.instructor || c.semester || c.location) && (
                <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-soft">
                  {c.instructor && (
                    <span className="inline-flex items-center gap-1">
                      <User className="h-3.5 w-3.5" /> {c.instructor}
                    </span>
                  )}
                  {c.location && (
                    <span className="inline-flex items-center gap-1">
                      <MapPin className="h-3.5 w-3.5" /> {c.location}
                    </span>
                  )}
                  {c.semester && <span>{c.semester}</span>}
                </div>
              )}
              <div className="mt-auto pt-5">
              <div className="flex gap-6 border-t border-rule-soft pt-4 text-sm text-ink-soft [&_b]:font-display [&_b]:text-2xl [&_b]:font-extrabold [&_b]:text-ink">
                <span>
                  <b className="tabular mr-1">{c.event_count}</b> deadlines
                </span>
                <span>
                  <b className="tabular mr-1">{c.syllabus_count}</b> {c.syllabus_count === 1 ? "syllabus" : "syllabi"}
                </span>
              </div>
              </div>
            </div>
          </Link>
        ))}
        {gi === groups.length - 1 && (
          <button
            onClick={() => setAdding(true)}
            className="flex min-h-[9rem] flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-rule text-sm font-semibold text-ink-soft transition hover:border-ink-faint hover:bg-white hover:text-ink"
          >
            <Plus className="h-5 w-5" /> Add another course
          </button>
        )}
      </div>
      </section>
      ))}
      </div>

      <RemoveCourseDialog
        course={removing}
        googleConnected={user?.google_connected}
        onClose={() => setRemoving(null)}
        onRemoved={() => {
          setRemoving(null);
          load();
        }}
      />

      <Modal open={adding} onClose={() => setAdding(false)} title={welcome ? "Welcome! Add your first course" : "Add a course"}>
        <CourseForm
          onCancel={() => setAdding(false)}
          onSaved={() => {
            setAdding(false);
            load();
          }}
        />
      </Modal>
    </AppShell>
  );
}
