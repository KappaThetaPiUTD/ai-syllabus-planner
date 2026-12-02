# AI Syllabus Planner

*Pledge project: ai-syllabus-planner*

Upload a college syllabus. AI finds every exam, quiz, homework, project and reading with its date. You review and fix the results, see everything on one dashboard and calendar, and sync to **Google Calendar**, **Apple Calendar / Outlook** (subscribe link) or import from **Canvas**.

Also: AI study sheets for exams, an assistant you can ask about your week (on the dashboard and its own page), course info and grade breakdowns pulled from the syllabus, classes from more than one school, Sign in with Google and password reset by email.

This is the full implementation of `AI Syllabus Planner.docx`.

```
syllabus-planner/
├── backend/            FastAPI + SQLAlchemy API (Python)
│   ├── app/
│   │   ├── main.py            app setup, CORS, /api/health
│   │   ├── models.py          users, courses, syllabi, events tables
│   │   ├── schemas.py         request/response shapes
│   │   ├── auth.py            password hashing + JWT
│   │   ├── routers/           auth, courses, syllabi, events, google, assistant, calendars
│   │   └── services/
│   │       ├── pdf.py         upload checks + PDF → text (pypdf)
│   │       ├── ics.py         calendar feed (Apple/Outlook) + Canvas feed reader
│   │       ├── study.py       exam study-sheet prompt
│   │       ├── limits.py      daily limits that protect the free AI quota
│   │       ├── mailer.py      password-reset email over SMTP (Gmail)
│   │       ├── llm.py         free AI providers: Gemini → Groq (→ optional Claude)
│   │       ├── extractor.py   text/PDF → structured events (AI, or rule-based fallback)
│   │       ├── assistant.py   "What do I have due next week?"
│   │       └── gcal.py        Google OAuth 2.0 + Calendar API
│   └── requirements.txt
├── frontend/           Next.js 14 + React + TypeScript + Tailwind
│   └── src/app/        /, /login, /signup, /forgot-password, /reset-password, /dashboard,
│                       /courses, /courses/[id], /upload, /review/[id], /events, /calendar,
│                       /study/[id], /assistant, /settings (calendar sync)
└── sample/CS3345_syllabus.pdf   demo syllabus
```

## Quick start (Windows)

You need **Python 3.10+** and **Node.js 18+**.

```powershell
# 1. Backend  (terminal 1)
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env          # then edit .env (see below)
.venv\Scripts\uvicorn app.main:app --reload --port 8000

# 2. Frontend (terminal 2)
cd frontend
npm install
copy .env.local.example .env.local
npm run dev
```

Open http://localhost:3000. Interactive API docs are at http://localhost:8000/docs.

On macOS/Linux, use `.venv/bin/...` and `cp` instead.

Or run `start.ps1` from the project root to open both servers in separate windows.

## Configuration (`backend/.env`)

| Variable | What it does |
|---|---|
| `SECRET_KEY` | Signs login tokens. Use a long random string (32+ characters). |
| `DATABASE_URL` | Defaults to SQLite (`syllabus.db`). For PostgreSQL/Supabase use `postgresql+psycopg://user:pass@host:5432/db` and `pip install "psycopg[binary]"`. |
| `GEMINI_API_KEY` | **Free.** Turns on AI extraction and the AI assistant. Get it at https://aistudio.google.com → "Get API key" (no credit card). |
| `GROQ_API_KEY` | **Free, optional backup.** Used if Gemini fails or hits its daily limit. Get it at https://console.groq.com/keys. Text only, so it can't read scanned PDFs. |
| `GEMINI_MODEL` / `GROQ_MODEL` | Default to `gemini-3.5-flash` / `llama-3.3-70b-versatile`. |
| `ANTHROPIC_API_KEY` | Optional, paid. Not needed. |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | Turn on the Google Calendar integration. |
| `GOOGLE_REDIRECT_URI` | Must exactly match the URI registered with Google. Default: `http://localhost:8000/api/google/callback`. |
| `FRONTEND_URL` | Where to send the user after Google sign-in. Default: `http://localhost:3000`. |
| `DEFAULT_TIMEZONE` | Timezone for timed events sent to Google and the calendar feed. Default: `America/Chicago`. |
| `SMTP_USER` / `SMTP_PASSWORD` | **Free.** A team Gmail address and its [App Password](https://myaccount.google.com/apppasswords) (needs 2-Step Verification). Turns on password-reset emails. Without them, the reset link is printed in the backend console. |
| `MAIL_FROM` | Optional "From" address. Defaults to `SMTP_USER`. |
| `PUBLIC_API_URL` | Optional. The backend's public URL for calendar feed links. Normally worked out automatically. |
| `MAX_UPLOAD_MB` / `MAX_PDF_PAGES` / `UPLOADS_PER_DAY` | Upload limits. Defaults: 10 MB, 60 pages, 20 uploads a day per student. |
| `QUESTIONS_PER_DAY` / `STUDY_SHEETS_PER_DAY` | Daily AI limits per student. Defaults: 60 and 10. |

## Google Calendar setup

1. Go to https://console.cloud.google.com, create a project, then go to **APIs & Services → Library** and enable the **Google Calendar API**.
2. Under **OAuth consent screen**, choose **External**, fill in the app name, and add your team's Google accounts as **Test users**.
3. Under **Credentials → Create credentials → OAuth client ID**, choose **Web application** and add the authorized redirect URI `http://localhost:8000/api/google/callback`.
4. Copy the client ID and secret into `backend/.env` and restart the backend.
5. In the app, open **Google Calendar** in the sidebar, click **Connect Google Calendar**, then **Sync**.

The app asks only for the `calendar.events` scope. It syncs only deadlines the student has **confirmed**. Edits and deletions update Google automatically.

The same OAuth client powers **Sign in with Google** (it only asks for name and email, and uses the same redirect URI), so there's nothing extra to set up.

## Apple Calendar, Outlook and Canvas

- **Calendar feed:** every student gets a private link on the **Calendar sync** page (`/api/calendars/feed/<token>.ics`). Apple Calendar, Outlook and Google can subscribe to it and refresh it every few hours. "Make a new link" cuts off the old one.
- **Canvas:** students paste their own Canvas *Calendar Feed* link (Canvas, Calendar, Calendar Feed). Assignments and exam-like events are imported and matched to courses by code (new courses are created). Canvas has no free way for an outside app to write *to* Canvas, so this only goes one way.

## Guard rails for the free tiers

- **Uploads:** files are checked before any AI request: empty, renamed non-PDFs, damaged or password-protected PDFs, more than 60 pages and more than 10 MB are refused with a clear message. One file at a time, at most 2 in progress and 20 a day per student.
- **Not a syllabus:** the AI (or a keyword check when AI is off) says when a file isn't a syllabus. The student can still choose "It is a syllabus, read it anyway".
- **AI quota:** the same PDF is never sent to the AI twice (results are cached by file hash). If every free model is out of quota, the app pauses AI calls for 5 minutes and uses the rule-based parser with a clear notice. Questions and study sheets have daily per-student limits.

## How it works

1. **Upload**: `POST /api/syllabi` saves the PDF and starts a background job. The frontend polls until it finishes.
2. **Read**: `services/pdf.py` pulls the selectable text out of the PDF with pypdf.
3. **Extract**: `services/extractor.py` asks the AI (via `services/llm.py`) for JSON matching a schema. For each item it returns title, type, ISO date, time, material covered, grade weight, the exact source line, and a 0–1 confidence score. The free **Gemini** API gets the PDF itself, so scanned PDFs work too. If Gemini fails, **Groq** gets the extracted text. With no keys, or if both fail, a regex/keyword parser runs instead.
4. **Review**: events are saved with `confirmed = false`. The review page highlights low-confidence items and shows the source line, and lets the student edit, delete or add items before confirming.
5. **Use**: confirmed events appear on the dashboard (with a weekly workload chart), the deadlines list, the calendar, and in the assistant.
6. **Sync**: `services/gcal.py` runs the OAuth flow and creates or updates Google Calendar events.

## Main API endpoints

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/auth/signup`, `/api/auth/login` | Create account / log in, returns a token |
| GET/POST/PUT/DELETE | `/api/courses[/{id}]` | Manage courses |
| POST | `/api/syllabi` | Upload a syllabus (multipart: `course_id`, `file`) |
| GET | `/api/syllabi/{id}` | Status, extracted text and events |
| POST | `/api/syllabi/{id}/confirm` · `/reprocess` | Approve results · run extraction again |
| GET/POST/PATCH/DELETE | `/api/events[/{id}]` | List (filters: start, end, course_id, type, confirmed, completed), create, edit, delete |
| GET | `/api/events/stats` | Dashboard numbers + workload by week |
| POST | `/api/assistant/ask` | Ask a question about your deadlines |
| GET | `/api/google/status` · `/auth-url` · `/callback` | Google OAuth |
| POST | `/api/google/sync` · `/disconnect` | Push events to Google / disconnect |

## Demo script

1. Sign up / log in. 2. Create course **CS 3345**. 3. Upload `sample/CS3345_syllabus.pdf`. 4. Watch it process. 5. Review the extracted items. 6. Change one date. 7. Confirm, then open the **Calendar**. 8. Connect and sync Google Calendar. 9. Ask the assistant *"What do I have due next week?"*

## Hosting it for free

| Part | Service (free plan) | Notes |
|---|---|---|
| Database | **Neon** (neon.tech) | Free Postgres; sleeps when idle and wakes automatically |
| Backend | **Render** (render.com) | Free web service; sleeps after 15 min idle, ~1 min to wake |
| Website | **Vercel** (vercel.com) | Free for hobby projects, made for Next.js |

### 1. Database (Neon)
1. Sign up at https://neon.tech with GitHub and create a project.
2. Copy the **connection string** (`postgresql://...neon.tech/neondb?sslmode=require`). The app creates its tables on first start.

### 2. Backend (Render)
1. Sign up at https://render.com with GitHub.
2. Choose **New → Blueprint** and pick this repo. Render reads `render.yaml`.
3. Fill in the values it asks for:
   - `DATABASE_URL`: the Neon connection string
   - `GEMINI_API_KEY` (and optionally `GROQ_API_KEY`)
   - `FRONTEND_URL`: put `http://localhost:3000` for now and update it after step 3
   - Google values: leave blank for now (see step 4)
   - `SMTP_USER` / `SMTP_PASSWORD`: optional, for password-reset emails
4. Deploy, then copy the backend URL, e.g. `https://ai-syllabus-planner-api.onrender.com`. Check `https://.../api/health`.

### 3. Website (Vercel)
1. Sign up at https://vercel.com with GitHub, then **Add New → Project** and import this repo.
2. Set **Root Directory** to `frontend`.
3. Add the environment variable `NEXT_PUBLIC_API_URL` = your Render backend URL (no trailing slash).
4. Deploy and copy the site URL, e.g. `https://ai-syllabus-planner.vercel.app`.
5. In Render, set `FRONTEND_URL` to that Vercel URL (this allows the site through CORS) and save. Render redeploys.

### 4. Google Calendar in production
In Google Cloud Console → Credentials → your OAuth client, add the authorized redirect URI
`https://<your-render-app>.onrender.com/api/google/callback`. Then set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and
`GOOGLE_REDIRECT_URI` (that same URL) in Render. While the OAuth app is in "Testing" mode, only Google accounts listed as
**test users** can connect.

### Free-tier caveats
- **First load after idle is slow:** the free Render backend sleeps after 15 minutes. The first request then takes about a minute.
  Open the site a minute before a demo.
- **Uploaded PDFs are temporary:** Render's free disk is wiped on restart. Extracted deadlines are safe in Neon, but
  "Re-run extraction" won't work on old uploads.
- Pushing to `main` redeploys both Vercel and Render automatically.

## Planner math (`backend/app/quant/`)

Pure functions (no database, no network), with the math explained in each module's docstring. Defaults live in `app/quant/defaults.toml`.

| Module | What it does | Endpoint |
|---|---|---|
| `weights.py` | % of grade per task: explicit weight, else its grading category (shared by the items in it; drop-lowest keeps the expected share), else ungraded/default | `GET /api/insights/tasks` |
| `effort.py` | Hours per task: `base(type) * (weight / ref)^0.5`, clipped; the student's own estimate wins | `GET /api/insights/tasks` |
| `load.py` | Weekly score = Σ weight × hours × proximity (work spread over the days before each deadline, ramping up), plus a 0-100 heat value | `GET /api/insights/load` |
| `crunch.py` | Clusters of 2+ high-weight deadlines within 7 days, and a "start by" date per task by scheduling backward from deadlines at N hours/day | `GET /api/insights/crunch` |
| `priority.py` | Upcoming tasks ranked by % of grade per estimated hour | `GET /api/insights/priorities` |
| `grades.py` | Category % (points-based, drop-lowest by percent, excused and bonus items), missing weights shared out, current grade, and the score needed on remaining work for a target (bisection) | `GET /api/courses/{id}/grades`, `/grades/what-if?target=90` |
| `forecast.py` | Monte Carlo final grade: per-category Beta draws around a prior-shrunk mean, with shared per-run ability; percentiles and P(letter) | `GET /api/courses/{id}/grades/forecast` |
| `plan.py` | "What should I do tonight?" for N hours: overdue, due soon, behind schedule, then best value; at most 2 h per task in a first pass | used by the chat agent |
| `calibrate.py` | The student's own pace per task type from "how long did it take?" answers: a two-level normal model on log(actual / estimate), student-wide then per type, shrunk toward 1 when there's little data | `POST /api/events/{id}/time`, `GET/DELETE /api/pace` |
| `schedule.py` | Study blocks in weekly free time minus busy times, earliest deadline first, with daily caps (4 h total, 2 h per task); work that won't fit is reported | `GET /api/schedule`, `GET/PUT /api/availability` |
| `memory.py` | Forgetting curve R = e^(-t/S); reviews when recall falls to 0.8, S grows after each review (less if reviewed too soon), plus a last review the day before the exam | `/api/topics`, `POST /api/topics/{id}/review` |

Busy times reach the scheduler only through `services/busy.py` (`BusySource`). Today it's empty, since free time is what the student enters. Adding a Google `freebusy` source later is one class and one `register()` call, with no scheduler change.

Grades are stored in `grading_categories` and `grade_entries` (scores encrypted at rest). Entries carry a `source` ("manual" today) and `external_id`, so a later Canvas sync can fill the same table.

## AI features (`backend/app/ai/`)

All model calls go through `ai/provider.py` (`LLMProvider`: the free Gemini, then Groq chain by default; `FakeProvider` in tests).

- **Syllabus extraction** (`extraction.py`, `schema.py`): PDF or text to JSON validated with Pydantic against `EXTRACTION_SCHEMA`: course details, grading categories (weight, drop-lowest), letter scale, late policy, and every dated item. **Every field has a confidence.** Answers are cached by file hash; without AI the rule-based parser fills the same format with low confidences.
- **Checks** (`checks.py`): category weights must add to about 100%, plus missing weights, duplicate categories, items heavier than their category, unreadable or far-off dates, and an out-of-order letter scale.
- **Review queue** (`review.py`, `GET /api/syllabi/{id}/review`, `POST /api/review/{item}`): every value below `REVIEW_CONFIDENCE_THRESHOLD` (0.75) and every anomaly is shown to the student, who confirms, fixes or removes it; fixes are written back to the course, category or deadline.
- **Planner chat agent** (`agent.py`, `tools.py`, `guard.py`, `POST /api/assistant/ask`): answers questions like "what should I do tonight?" by calling tools over the student's data and the quant math (deadlines, week load, crunches, priorities, start dates, a tonight plan from `quant/plan.py`, and grades if allowed). It works with any model that returns JSON. **It never invents dates or grades:** every date and percentage in an answer is checked against the tool results; one repair attempt, then an answer built straight from the data. **Grades stay on the server by default:** grade questions are answered locally, and grade tools are only offered to the AI if the student turns on "Let the AI see my grades" (`PATCH /api/auth/me`).
- **Canvas vs syllabus** (`reconcile.py`, `POST /api/reconcile`, run after every Canvas sync): pairs Canvas items with syllabus deadlines by title (abbreviations normalized, numbers must agree), type and date, with no model call. Clear same-date duplicates (score 0.8+, e.g. "HW11" and "HW 11") are merged automatically; unclear duplicates and date mismatches become proposed changes the student settles: keep one, use the Canvas date, keep the syllabus date, or "they're different". It also runs after a syllabus is confirmed. Past work and school-calendar dates are calendar-only (`Event.listing`); the student can move them into the deadlines. Full feature list: [docs/FEATURES.md](docs/FEATURES.md). A Canvas sync never silently changes a date that came from a syllabus.
- **Changes from announcements** (`changes.py`, `POST /api/changes/detect`): the student pastes an email or announcement; the model lists changes (moved dates, new times, cancellations, new items, weights, rooms) and every one is checked in code: its quote must be in the message, the deadline must match by title, and a new date must be written there (or a weekday in the next two weeks). Works without AI using a rule-based reader. Nothing is applied until the student picks an option (`GET /api/changes`, `POST /api/changes/{id}`). The message is never stored or logged; only the short quote is kept, encrypted.
- **Flashcards and practice** (`materials.py`, `POST /api/events/{id}/materials`): from pasted or uploaded notes, matched to the exam's topics. Each item must quote the line of the notes it came from, or it is dropped. Cards are reviewed on the same forgetting curve as topics, and rating a card counts as reviewing its topic (once a day). Notes are not stored.
- **Eval set** (`backend/tests/eval/`): 3 hand-labelled syllabi in different styles with recorded model answers. `python -m app.ai.eval` scores the recordings offline; `--live` re-runs them against the real model (3 free requests), `--record` saves new recordings.

## Privacy and security (FERPA)

- **Encrypted at rest:** Google OAuth tokens, the Canvas feed link and the private calendar-feed token are stored encrypted (Fernet, `app/security.py`). Set `ENCRYPTION_KEY` in production (Render generates one from `render.yaml`); several comma-separated keys rotate. Without it, a key is derived from `SECRET_KEY`. Secrets saved before encryption existed are encrypted automatically on startup.
- **Feed links** are looked up by a keyed hash, not by the stored token.
- **Logs never contain** syllabus text, grades, emails or reset links. Tokens, OAuth codes and feed secrets are redacted from every log line, including the access log. Processing errors log only the error type.
- Local password-reset testing without SMTP: set `DEV_PRINT_EMAILS=1` to print the email to the console.

## Tests

```bash
cd backend
pip install -r requirements-dev.txt
python -m pytest
```

Tests use a temporary SQLite database with AI and email turned off, so they cost nothing and never touch real data.

## Notes

- Free-tier AI limits are small (Gemini Flash may allow only a few dozen requests a day). Each syllabus upload uses 1 request and each assistant question uses 1. If you hit the limit, the app falls back automatically.
- `sqlalchemy` is pinned below 2.1 because 2.1 requires compiled extensions that some Windows security policies (Smart App Control) block.
- Past exams, quizzes and presentations are marked done automatically the day after. Untick one and it stays unticked. Homework is never auto-checked, so it shows as overdue.
- New database columns are added automatically on startup (`add_missing_columns` in `database.py`), so existing Neon data keeps working after an update.
