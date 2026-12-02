// Thin client for the FastAPI backend. The login token lives in localStorage.
// Set in frontend/.env.production for the deployed site; local dev talks to localhost.
const PRODUCTION_API_URL = "https://ai-syllabus-planner-api.onrender.com";
export const API_URL = (
  process.env.NEXT_PUBLIC_API_URL ||
  (process.env.NODE_ENV === "production" ? PRODUCTION_API_URL : "http://localhost:8000")
).replace(/\/+$/, "");

export type EventType = "exam" | "quiz" | "homework" | "project" | "reading" | "lab" | "presentation" | "other";
export const EVENT_TYPES: EventType[] = ["exam", "quiz", "homework", "project", "reading", "lab", "presentation", "other"];

export interface User {
  id: number;
  email: string;
  name: string;
  google_connected: boolean;
  google_email: string | null;
  share_grades_with_ai: boolean;
  is_admin?: boolean;
}

export interface GradeItem {
  category: string;
  weight: string;
}

export interface Course {
  id: number;
  code: string;
  name: string;
  instructor: string;
  semester: string;
  school: string;
  instructor_email: string;
  location: string;
  meeting_times: string;
  office_hours: string;
  description: string;
  color: string;
  event_count: number;
  syllabus_count: number;
  grading: GradeItem[];
  auto_created: boolean;
}

export interface CalEvent {
  id: number;
  course_id: number;
  syllabus_id: number | null;
  title: string;
  type: EventType;
  due_date: string; // YYYY-MM-DD
  due_time: string | null; // HH:MM:SS
  description: string;
  weight: string;
  est_hours: number | null;
  completed: boolean;
  /** deadline: in the deadlines list too. calendar: a school date (holiday...). earlier: was due
   *  before the student added it. The last two show on the calendar only. */
  listing: "deadline" | "calendar" | "earlier";
  source_text: string;
  confidence: number;
  confirmed: boolean;
  google_event_id: string | null;
  external_uid: string | null;
  has_study_sheet: boolean;
  course_code: string;
  course_color: string;
}

export interface Syllabus {
  id: number;
  course_id: number;
  filename: string;
  status: "uploaded" | "processing" | "review" | "confirmed" | "failed" | "rejected";
  method: string;
  summary: string;
  error: string;
  uploaded_at: string;
  text_length: number;
  event_count: number;
  text?: string;
  events?: CalEvent[];
}

export interface Stats {
  total: number;
  completed: number;
  due_this_week: number;
  overdue: number;
  upcoming_exams: number;
  needs_review: boolean;
  weeks: { week_start: string; count: number; exams: number; load: number; hours: number; heat: number }[];
}

export interface StartSuggestion {
  task_id: number;
  title: string;
  due: string;
  hours: number;
  start_by: string;
  late_by_days: number;
}

export interface Crunch {
  start: string;
  end: string;
  task_ids: number[];
  tasks: { id: number; title: string; course_code: string }[];
  total_weight: number;
  total_hours: number;
  suggestions: StartSuggestion[];
}

export interface Priority {
  task_id: number;
  title: string;
  course_code: string;
  due: string;
  weight: number;
  hours: number;
  points_per_hour: number;
}

export const PROVIDER_NAMES: Record<string, string> = {
  gemini: "Google Gemini",
  groq: "Groq (Llama)",
  claude: "Claude",
  ai: "AI",
  rules: "the rule-based parser",
};
export const providerName = (m: string) => PROVIDER_NAMES[m] ?? m;

export interface AskResult {
  answer: string;
  method: string; // AI provider, "local" (worked out without AI) or "rules"
  events: CalEvent[];
  tools: string[];
  verified: boolean;
}

/** One line under an answer saying where it came from. */
export function answerSource(method: string, verified: boolean): string {
  if (method === "local") return "Worked out from your planner, without AI";
  if (method === "rules") return "Straight from your planner (AI unavailable)";
  return `${providerName(method)}${verified ? ", checked against your data" : ""}`;
}

export type ChatTurn = { role: "user" | "assistant"; text: string };

/** The last few turns, sent so follow-up questions make sense. */
export function recentHistory(msgs: { role: "user" | "assistant"; text: string }[], max = 6): ChatTurn[] {
  return msgs.slice(-max).map((m) => ({ role: m.role, text: m.text.slice(0, 1500) }));
}

export interface Health {
  status: string;
  ai_enabled: boolean;
  ai_providers: string[];
  google_configured: boolean;
  google_redirect_ok?: boolean;
  email_configured?: boolean;
  limits?: { max_upload_mb: number; max_pdf_pages: number; uploads_per_day: number };
}

const TOKEN_KEY = "sp_token";

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token: string | null) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* ignore */
  }
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export async function api<T = unknown>(path: string, options: RequestInit & { json?: unknown } = {}): Promise<T> {
  const headers = new Headers(options.headers);
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let body = options.body;
  if (options.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(options.json);
  }
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { ...options, headers, body });
  } catch {
    throw new ApiError(0, `Can't reach the backend at ${API_URL}. Is it running?`);
  }
  if (res.status === 401 && typeof window !== "undefined" && !path.startsWith("/api/auth/login")) {
    setToken(null);
    if (!window.location.pathname.startsWith("/login")) window.location.href = "/login";
  }
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const data = await res.json();
      msg = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, msg);
  }
  return res.json() as Promise<T>;
}

/**
 * The page's ?query as it was when the page opened. Read it once (pages tidy the address bar
 * afterwards, and React runs effects twice in development).
 */
const firstQuery = new Map<string, URLSearchParams>();
export function initialQuery(): URLSearchParams {
  if (typeof window === "undefined") return new URLSearchParams();
  const key = window.location.pathname;
  if (!firstQuery.has(key)) {
    firstQuery.set(key, new URLSearchParams(window.location.search));
    // forget it after this visit so the next visit reads its own link
    setTimeout(() => firstQuery.delete(key), 3000);
  }
  return firstQuery.get(key)!;
}

/** Turn "20%" / "20" / "20 percent" into 20, or null. */
export function pct(w: string): number | null {
  const m = w.match(/(\d+(?:\.\d+)?)\s*(%|percent|pts?|points)?/i);
  return m ? Number(m[1]) : null;
}

// ---------- date helpers ----------
export function parseDate(d: string): Date {
  const [y, m, day] = d.split("-").map(Number);
  return new Date(y, m - 1, day);
}

export function toISODate(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

export function fmtDate(d: string, opts: Intl.DateTimeFormatOptions = { weekday: "short", month: "short", day: "numeric" }) {
  return parseDate(d).toLocaleDateString(undefined, opts);
}

export function fmtTime(t: string | null) {
  if (!t) return "";
  const [h, m] = t.split(":").map(Number);
  const d = new Date();
  d.setHours(h, m);
  return d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
}

export function daysUntil(d: string): number {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return Math.round((parseDate(d).getTime() - today.getTime()) / 86400000);
}

export function relativeDay(d: string): string {
  const n = daysUntil(d);
  if (n === 0) return "Today";
  if (n === 1) return "Tomorrow";
  if (n === -1) return "Yesterday";
  if (n < 0) return `${-n} days ago`;
  return `In ${n} days`;
}

// ---------------------------------------------------------------- study plan (phase 5)

export interface StudyBlock {
  day: string; // YYYY-MM-DD
  start: string; // HH:MM
  end: string;
  minutes: number;
  kind: "work" | "review";
  event_id: number | null;
  course_id: number | null;
  review_key: string | null;
  title: string;
  course_code: string;
  due: string | null;
}

export interface Shortfall {
  event_id: number;
  title: string;
  course_code: string;
  due: string;
  hours_short: number;
}

export interface StudySchedule {
  today: string;
  days: number;
  default_availability: boolean;
  busy_sources: string[];
  free_hours: number;
  planned_hours: number;
  blocks: StudyBlock[];
  shortfalls: Shortfall[];
  missed_reviews: string[];
}

export interface FreeBlock {
  weekday: number; // 0 = Monday
  start: string; // HH:MM
  end: string;
}

export interface Availability {
  default: boolean;
  blocks: FreeBlock[];
  hours_per_week: number;
}

export interface PaceType {
  type: EventType;
  multiplier: number;
  low: number;
  high: number;
  samples: number;
}

export interface Pace {
  answers: number;
  types: PaceType[];
}

export type RecallGrade = "forgot" | "hard" | "good" | "easy";

export interface Topic {
  id: number;
  course_id: number;
  event_id: number | null;
  name: string;
  studied: boolean;
  stability_days: number | null;
  last_reviewed: string | null;
  reviews: number;
  lapses: number;
  next_review: string | null;
  due: boolean;
  planned_reviews: string[];
  recall_on_exam_if_planned: number | null;
  recall_on_exam_if_stopped: number | null;
  exam_date: string | null;
}

/** "19:00" -> "7 PM", "19:30" -> "7:30 PM" */
export function fmtClock(hhmm: string): string {
  const [h, m] = hhmm.split(":").map(Number);
  const d = new Date(2000, 0, 1, h, m);
  return d.toLocaleTimeString(undefined, { hour: "numeric", minute: m ? "2-digit" : undefined });
}

/** 90 -> "1h 30m", 45 -> "45m" */
export function fmtMinutes(min: number): string {
  const h = Math.floor(min / 60);
  const m = Math.round(min % 60);
  return h && m ? `${h}h ${m}m` : h ? `${h}h` : `${m}m`;
}

// ---------------------------------------------------------------- changes and study materials (phase 6)

export interface ProposedChange {
  id: number;
  source: "canvas" | "message";
  kind: "duplicate" | "date" | "time" | "weight" | "cancelled" | "new_item" | "location";
  status: "pending" | "done" | "ignored" | "stale";
  resolution: string;
  message: string;
  evidence: string;
  confidence: number;
  old_value: string;
  new_value: string;
  event_id: number | null;
  event_title: string | null;
  course_id: number | null;
  course_code: string | null;
  options: { key: string; label: string }[];
  created_at: string;
}

export interface DetectResult {
  method: string;
  found: number;
  changes: ProposedChange[];
  already_known: number;
  unconfirmed: string[];
}

export interface StudyItem {
  id: number;
  kind: "card" | "question";
  prompt: string;
  answer: string;
  choices: string[];
  explanation: string;
  source: string;
  topic_id: number | null;
  topic: string | null;
  reviews: number;
  next_review: string;
  due: boolean;
}

export interface MaterialsResult {
  items: StudyItem[];
  dropped: number;
  suggested_topics: string[];
  notes_truncated: boolean;
  method: string;
}
