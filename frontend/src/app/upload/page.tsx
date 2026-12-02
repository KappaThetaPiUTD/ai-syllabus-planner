"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import AppShell from "@/components/AppShell";
import CourseForm from "@/components/CourseForm";
import { buddy } from "@/components/Buddy";
import Mascot from "@/components/Mascot";
import { Check, FileText, FileUp, Plus } from "lucide-react";
import { ErrorBox, Modal, PageHeader } from "@/components/ui";
import { api, API_URL, getToken, type Course, type Health, type Syllabus } from "@/lib/api";

const STAGES = [
  { key: "uploaded", label: "Uploading the file" },
  { key: "processing", label: "Reading the syllabus and marking dates" },
  { key: "review", label: "Ready for you to check" },
];

export default function UploadPage() {
  const router = useRouter();
  const [courses, setCourses] = useState<Course[]>([]);
  const [courseId, setCourseId] = useState<number | "">("");
  const [file, setFile] = useState<File | null>(null);
  const [drag, setDrag] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<Syllabus | null>(null);
  const [pending, setPending] = useState<Syllabus[]>([]);
  const [health, setHealth] = useState<Health | null>(null);
  const [adding, setAdding] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const [welcome, setWelcome] = useState(false);
  const madeCourse = useRef(false); // this upload created its own course

  async function loadCourses(selectId?: number) {
    const cs = (await api<Course[]>("/api/courses")).filter((c) => !c.auto_created);
    setCourses(cs);
    const p = new URLSearchParams(window.location.search);
    setWelcome(p.has("welcome"));
    const fromUrl = Number(p.get("course"));
    // Default: no course picked, so it's made from the syllabus.
    setCourseId(selectId ?? (cs.some((c) => c.id === fromUrl) ? fromUrl : ""));
  }

  useEffect(() => {
    loadCourses().catch((e) => setError(e.message));
    api<Syllabus[]>("/api/syllabi").then((s) => setPending(s.filter((x) => x.status === "review")));
    api<Health>("/api/health").then(setHealth);
  }, []);

  // Poll the background job until extraction finishes.
  const polling = job !== null && job.id > 0 && (job.status === "uploaded" || job.status === "processing");
  useEffect(() => {
    if (!polling || !job) return;
    const t = setInterval(async () => {
      try {
        const s = await api<Syllabus>(`/api/syllabi/${job.id}`);
        setJob(s);
        if (s.status === "review") {
          buddy("found", { count: s.event_count });
          router.push(`/review/${s.id}`);
        } else if (s.status === "rejected") buddy("idle", { text: "Hmm, I don't think that one's a syllabus." });
        else if (s.status === "failed") buddy("idle");
      } catch {
        /* keep polling; a free server can hiccup while it wakes up */
      }
    }, 1500);
    return () => clearInterval(t);
  }, [polling, job, router]);

  const maxMb = health?.limits?.max_upload_mb ?? 10;
  const maxPages = health?.limits?.max_pdf_pages ?? 60;

  async function readAnyway() {
    if (!job) return;
    setError(null);
    try {
      setJob(await api<Syllabus>(`/api/syllabi/${job.id}/reprocess?force=true`, { method: "POST" }));
      buddy("reading");
    } catch (e) {
      setError((e as Error).message);
    }
  }

  function startOver() {
    // Not a syllabus after all: remove the empty course this upload created.
    if (job && madeCourse.current) api(`/api/courses/${job.course_id}`, { method: "DELETE" }).catch(() => {});
    madeCourse.current = false;
    setJob(null);
    setFile(null);
    setError(null);
  }

  async function upload() {
    if (!file) return;
    setError(null);
    const fd = new FormData();
    if (courseId) fd.append("course_id", String(courseId));
    madeCourse.current = !courseId;
    fd.append("file", file);
    setJob({ id: 0, status: "uploaded" } as Syllabus);
    try {
      const res = await fetch(`${API_URL}/api/syllabi`, {
        method: "POST",
        headers: { Authorization: `Bearer ${getToken()}` },
        body: fd,
      });
      if (!res.ok) {
        const detail = await res.json().then((d) => d.detail).catch(() => null);
        throw new Error(detail || (res.status === 413 ? `That file is over ${maxMb} MB.` : `Upload failed (${res.status}).`));
      }
      setJob(await res.json());
      buddy("reading");
    } catch (e) {
      setJob(null);
      setError((e as Error).message);
    }
  }

  function pickFiles(list: FileList | null | undefined) {
    if (!list || list.length === 0) return;
    if (list.length > 1) {
      setError(`That's ${list.length} files. Upload one syllabus at a time so each one gets checked properly.`);
      return;
    }
    const f = list[0];
    if (!/\.(pdf|txt)$/i.test(f.name)) {
      setError(`"${f.name}" isn't a PDF. Choose the syllabus PDF (or a .txt file).`);
      return;
    }
    if (f.size === 0) {
      setError(`"${f.name}" is empty.`);
      return;
    }
    if (f.size > maxMb * 1024 * 1024) {
      setError(`"${f.name}" is ${(f.size / 1024 / 1024).toFixed(0)} MB. The limit is ${maxMb} MB, and a syllabus is usually under 2 MB.`);
      return;
    }
    setError(null);
    setFile(f);
  }

  const stageIndex = job ? STAGES.findIndex((s) => s.key === job.status) : -1;

  return (
    <AppShell>
      <PageHeader
        title={welcome ? "Upload your first syllabus" : "Upload a syllabus"}
        sub={
          <>
            {health?.ai_enabled ? "AI" : "The rule-based parser"} finds the exams, quizzes, homework, projects and readings, and sets up the course
            (name, professor, semester, room, grading) for you. You check everything before it&apos;s saved.
          </>
        }
      />

      <div className="grid gap-6 lg:grid-cols-[1fr_20rem]">
        <section className="card space-y-5 p-6">
          <ErrorBox message={error} />
          {job?.status === "rejected" ? (
            <div className="py-6 text-center">
              <Mascot className="mx-auto h-20 w-20" mood="sleepy" />
              <h2 className="mt-4 font-display text-3xl font-extrabold">This doesn&apos;t look like a syllabus</h2>
              <p className="mx-auto mt-2 max-w-md text-ink-soft">{job.error}</p>
              <div className="mt-6 flex flex-wrap justify-center gap-2">
                <button className="btn-primary" onClick={startOver}>
                  Upload a different file
                </button>
                <button className="btn-secondary" onClick={readAnyway}>
                  It is a syllabus, read it anyway
                </button>
              </div>
            </div>
          ) : !job || job.status === "failed" ? (
            <>
              <div
                role="button"
                tabIndex={0}
                onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && inputRef.current?.click()}
                onDragOver={(e) => {
                  e.preventDefault();
                  setDrag(true);
                }}
                onDragLeave={() => setDrag(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDrag(false);
                  pickFiles(e.dataTransfer.files);
                }}
                onClick={() => inputRef.current?.click()}
                className={`flex cursor-pointer flex-col items-center rounded-xl border-2 border-dashed px-6 py-14 text-center transition-colors ${
                  drag ? "border-brand-500 bg-brand-50" : file ? "border-ink/30 bg-paper" : "border-rule hover:border-ink-faint hover:bg-paper"
                }`}
              >
                {file ? (
                  <>
                    <FileText className="h-10 w-10 text-ink" strokeWidth={1.5} />
                    <div className="mt-3 font-bold">{file.name}</div>
                    <div className="muted">{(file.size / 1024).toFixed(0)} KB. Click to choose a different file.</div>
                  </>
                ) : (
                  <>
                    <FileUp className={`h-10 w-10 ${drag ? "text-brand-600" : "text-ink-faint"}`} strokeWidth={1.5} />
                    <div className="mt-3 font-bold">Drop your syllabus PDF here</div>
                    <div className="muted">
                      or click to choose one. PDF, up to {maxMb} MB and {maxPages} pages.
                    </div>
                  </>
                )}
                <input ref={inputRef} type="file" accept=".pdf,.txt" className="hidden" onChange={(e) => {
                    pickFiles(e.target.files);
                    e.target.value = "";
                  }} />
              </div>

              {courses.length > 0 && (
                <div>
                  <label className="label" htmlFor="course">
                    Course
                  </label>
                  <select
                    id="course"
                    className="input"
                    value={courseId}
                    onChange={(e) => setCourseId(e.target.value ? Number(e.target.value) : "")}
                  >
                    <option value="">Set it up from the syllabus (automatic)</option>
                    {courses.map((c) => (
                      <option key={c.id} value={c.id}>
                        Add to {c.code}
                        {c.name && `: ${c.name}`}
                      </option>
                    ))}
                  </select>
                  <p className="mt-1.5 text-xs text-ink-soft">
                    If you already have this course, the new deadlines are added to it either way.
                  </p>
                </div>
              )}

              {job?.status === "failed" && <ErrorBox message={`Processing failed: ${job.error}`} />}

              <button className="btn-primary w-full py-3 text-base" disabled={!file} onClick={upload}>
                Find the deadlines
              </button>
            </>
          ) : (
            <div className="py-8">
              <Mascot className="mx-auto h-16 w-16 animate-pulse" mood="reading" />
              <h2 className="mt-3 text-center font-display text-3xl font-extrabold">Reading {file?.name ?? job.filename}</h2>
              <ol className="mx-auto mt-8 max-w-sm">
                {STAGES.map((s, i) => {
                  const done = i < stageIndex;
                  const now = i === stageIndex;
                  return (
                    <li key={s.key} className="relative flex gap-4 pb-6 last:pb-0">
                      {i < STAGES.length - 1 && <span className={`absolute left-[15px] top-8 h-[calc(100%-2rem)] w-0.5 ${done ? "bg-ink" : "bg-rule"}`} />}
                      <span
                        className={`relative flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-sm font-bold ${
                          done ? "bg-ink text-hi" : now ? "bg-hi text-ink ring-4 ring-hi-soft" : "border-2 border-rule text-ink-faint"
                        }`}
                      >
                        {done ? <Check className="h-4 w-4" strokeWidth={3} /> : i + 1}
                      </span>
                      <span className={`pt-1 ${now ? "font-bold" : done ? "text-ink" : "text-ink-faint"}`}>
                        {s.label}
                        {now && i < 2 && <span className="ml-2 inline-block h-3.5 w-3.5 animate-spin rounded-full border-2 border-ink border-t-transparent align-[-2px]" />}
                      </span>
                    </li>
                  );
                })}
              </ol>
              <p className="muted mt-8 text-center">A long syllabus usually takes 15 to 60 seconds.</p>
            </div>
          )}
        </section>

        <aside className="space-y-4">
          <section className="card">
            <h2 className="h2 mb-3">Waiting for review</h2>
            {pending.length === 0 ? (
              <p className="muted">Nothing waiting.</p>
            ) : (
              <ul className="space-y-2">
                {pending.map((s) => (
                  <li key={s.id}>
                    <Link href={`/review/${s.id}`} className="block rounded-xl bg-hi-soft p-3 text-sm transition-colors hover:bg-hi">
                      <div className="truncate font-bold">{s.filename}</div>
                      <div className="text-xs text-[#5C4A00]">{s.event_count} items to check</div>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </section>
          <p className="px-1 text-sm text-ink-soft">
            Trying it out? Upload <code className="rounded bg-rule-soft px-1 text-[13px]">sample/CS3345_syllabus.pdf</code> from the project folder.
          </p>
        </aside>
      </div>

      <Modal open={adding} onClose={() => setAdding(false)} title="Add a course">
        <CourseForm
          onCancel={() => setAdding(false)}
          onSaved={(c) => {
            setAdding(false);
            loadCourses(c.id);
          }}
        />
      </Modal>
    </AppShell>
  );
}
