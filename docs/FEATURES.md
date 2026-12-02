# Syllabus Planner: every feature

A student planner that reads your syllabi, pulls in Canvas, and turns all of it into one list of
deadlines, a study plan, grade math and study materials. It runs on free services only: Vercel
(website), Render (backend), Neon (database), and the free tiers of Gemini and Groq (AI).

Contents
1. Accounts and privacy
2. Getting your courses in: syllabus upload, review, Canvas
3. Deadlines and the calendar
4. Dashboard
5. Planner math: weekly load, crunches, grade per hour
6. Study plan: free time, scheduling, your pace
7. Memory: topics and spaced review
8. Grades: what-if and forecast
9. Study sheets, flashcards and practice
10. Changes to check: Canvas vs syllabus, announcements
11. Calendar sync: Google, Apple, Outlook
12. Paige, the assistant
13. Limits that keep it free
14. Under the hood

---

## 1. Accounts and privacy

- **Sign up, log in, log out.** Email and password. Passwords are hashed. Sessions use signed tokens.
- **Forgot password.** A one-time reset link is emailed and works once. If email isn't set up, the app says so.
- **Built for FERPA-sensitive data.**
  - Google tokens, the Canvas link and the private calendar-feed token are **encrypted at rest**. Keys can be rotated.
  - Logs never contain syllabus text, grades, emails, reset links or tokens. A redaction filter covers every log line, including the access log. Errors log only their type.
  - Announcements you paste are never stored. Only the short quote behind a proposed change is kept, encrypted.
  - Notes you paste for flashcards are not stored.
  - Grades never go to the AI unless you turn on **"Let the AI see my grades"** (off by default).
- **Every student sees only their own data.** Every endpoint checks ownership.

## 2. Getting your courses in

### Syllabus upload
- Upload a PDF or text file to an existing course, or let the upload create the course.
- **The file is checked before any AI call.** These are refused with a clear message:
  - empty files, or renamed files that aren't really PDFs
  - damaged or password-protected PDFs
  - more than 60 pages or more than 10 MB
- **Is it a syllabus?** The AI (or a keyword check) says when a file isn't one. You can still choose "It is a syllabus, read it anyway".
- **What extraction pulls out:**
  - course code, name, instructor, email, semester, school, room, meeting times and office hours
  - grading categories with weights and drop-lowest rules
  - the letter-grade scale and the late policy
  - every dated item (exams, quizzes, homework, projects, readings, labs, presentations), with time, weight and what it covers
- **Every field gets a confidence score.**
- **Sanity checks:**
  - weights that don't add up to about 100%
  - missing or duplicate categories
  - items heavier than their category
  - unreadable or far-off dates (wrong year)
  - an out-of-order letter scale
- **Same course twice is avoided.** If the course code matches a course you already have (from Canvas or an earlier upload), the syllabus joins it.
- **Blank course details are filled in.** Anything you typed yourself is never overwritten.
- **Dates that aren't deadlines:**
  - School-calendar dates (holidays, spring break, last day of classes, drop deadline) go on the calendar only.
  - So does work that was already due before you uploaded. See section 3.
- **Without AI.** A rule-based parser fills the same format, with low confidences, so it still works when the AI is unavailable.
- **Caching.** The same file is never sent to the AI twice; the answer is cached by file hash. "Read it again" forces a fresh read.

### Review
- **The review page** shows every deadline found, in an editable table. You can:
  - keep or remove each row, edit any field, add rows by hand
  - filter to just the unsure ones (low confidence is highlighted)
- **Review queue.** Every value below 75% confidence and every sanity-check warning is listed on its own. You confirm, fix or remove each one, and fixes are written back to the course, category or deadline.
- Nothing shows up in your planner until you confirm.

### Canvas
- Paste your Canvas **Calendar Feed** link (Canvas, Calendar, Calendar Feed). It's checked to be a real Canvas feed and stored encrypted.
- **What comes in:** assignments, plus calendar events that look like exams, quizzes, projects or presentations. Ordinary class meetings are skipped.
- **Course matching.** Items are matched to your courses by course code, and missing courses are created.
- **Past and school dates.** Past assignments and school-calendar dates come in as calendar-only.
- **Sync again any time.** Re-syncing updates existing items and never makes copies.
- **Duplicates are merged automatically.** Each sync pairs Canvas items with syllabus deadlines (details in section 10). Clear duplicates like "HW11" from Canvas and "HW 11" from the syllabus are merged on their own. Anything unclear goes to **Changes to check**.
- **Syllabus dates win.** A Canvas sync never silently changes a date that came from your syllabus. A different Canvas date becomes a proposed change instead.
- **Disconnecting** forgets the link and keeps the deadlines.

## 3. Deadlines and the calendar

### Deadlines page
- Every confirmed deadline from every class, grouped by month.
- **Filters:** course, type, search, and Upcoming / Overdue / Past / Done / All with counts. Filters are kept in the URL, so a view can be bookmarked.
- Tick an item done. Click one to edit everything: title, course, type, date, time, details, weight, and your own hour estimate.
- **Earlier items.**
  - Work due before you added the syllabus or Canvas sits on the calendar only, so a new account isn't full of "overdue".
  - A note on the Deadlines page lists these items with **Turned in** and **Still to do**.
  - **Still to do** moves the item into your deadlines, where it shows as overdue until you finish it.
- **Your choice for every item:**
  - Any deadline can be set to **Calendar only**.
  - Any school-calendar date can be set to **Track it as a deadline**.
- Exams, quizzes and presentations are ticked done automatically once their day passes. Untick one and it stays unticked.
- Exams and quizzes link straight to their study sheet.

### Calendar
- **Month view**, Monday first, with today highlighted.
- Items are colored by type and marked with their course color.
- Calendar-only items have a **dashed outline**.
- Show or hide each course.
- Double-click a day to add a deadline. Click an item to edit it.
- Opens on the first month that has deadlines. Dashboard links jump to a specific day.

### Courses
- A course list with color, code, name and instructor.
- **Each course page shows:**
  - details: instructor, email, room, meeting times, office hours
  - grading categories and policies
  - its syllabi and its deadlines
- Edit or delete courses.

## 4. Dashboard

- **This week strip.** What's due, day by day.
- **Overdue.** Overdue work, ticked off from right there.
- **Study plan, next 3 days.** The scheduled study blocks (section 6).
- **After this week.** What comes next.
- **How heavy each week is.** A heatmap of upcoming weeks, colored by workload.
- **Next exam.** Countdown and a link to its study sheet.
- **Most grade per hour.** The work that earns the most grade for the time it takes.
- **Courses.** Your course list.
- **Banners.** Shown when a syllabus still needs review, or when there are changes to check.

## 5. Planner math (`backend/app/quant/`)

All of this is plain, tested math. No AI is involved.

- **Hours estimate per task.** By type (an exam takes longer than a reading), scaled by weight and by your learned pace (section 6). Your own estimate always wins.
- **Weekly load.**
  - Each task's hours are spread over the days before it's due.
  - Each week gets a 0–100 load score and an hours total.
  - Unfinished overdue work counts toward this week.
- **Crunch detection.** Finds clusters of big deadlines close together and says when to start so they don't pile up.
- **Points per hour.** Percent of final grade divided by estimated hours. It ranks what's worth doing first.
- **Weight resolution.**
  - An item's grade weight comes from its own stated weight, or else from its category's weight split across the items in that category.
  - Drop-lowest rules are taken into account.
- **Start dates.** When to start each task to finish on time, working backwards from the due date.
- **Tonight plan.** For the next N hours: overdue first, then due soon, then behind schedule, then best grade per hour.
- **Settings.** All the constants live in `defaults.toml` and are validated on load.

## 6. Study plan

- **Free time.** Set the hours you can study each day of the week. Until you do, sample evenings are used and the app tells you so.
- **Scheduler.** Places study blocks in your free time, earliest deadline first, with these limits:
  - 30–120-minute blocks in 15-minute steps
  - at most 4 hours a day in total, and at most 2 hours on any one task per day
  - review sessions included (section 7)
- **Shortfalls.** When there isn't enough free time before a due date, it says how many hours short you are and for what, and suggests adding time or starting earlier.
- **Busy times.** Behind a "busy times" interface, so Google Calendar free/busy can plug in later.
- **Learning your pace.**
  - When you tick something done, you're asked how long it really took.
  - A Bayesian model learns how your real time compares to the estimate:
    - across all your work, and per task type
    - clipped to between 0.33× and 3×, with an 80% range shown
  - Future estimates use your pace. You can see and reset it on the Study plan page.

## 7. Memory: topics and spaced review

- **Topics per exam.** Suggested from the deadline's description and the syllabus, or added by hand.
- **Rating recall.** After studying a topic, rate it Again, Hard, Good or Easy. Recall is modeled with a forgetting curve: R = e^(−t/S).
- **When reviews are due.** When predicted recall drops to 80%, plus a final review the day before the exam if recall would be under 90%.
- **Reviews in the plan.** Review sessions show up in the study plan next to regular work.

## 8. Grades

- **Entering grades.** Enter scores per category, optionally linked to a deadline. Weights and drop-lowest come from the syllabus and can be edited.
- **Current grade.** Shown with each category's average.
- **What-if.** The score you'd need on all remaining work to reach a target grade.
- **Forecast.** A Monte Carlo simulation of your final grade: a likely range, and the chance of each letter grade on your course's own scale.
- Grade storage is separate from how grades get entered, so a Canvas grades import could be added later.

## 9. Study sheets, flashcards and practice

- **Study sheet for an exam or quiz.** Built by the AI from the syllabus and the course's other deadlines:
  - what it covers and the key ideas
  - practice questions with answers you can reveal
  - a day-by-day study plan
  - printable, and exportable to LaTeX
- **Flashcards and practice from your notes.** Paste notes or upload a file for an exam.
  - The AI makes flashcards and multiple-choice questions, matched to the exam's topics.
  - **Every item must quote the line of your notes it came from, or it's dropped**, so nothing is made up.
  - It suggests new topics your notes cover.
- **Reviewing.** Flip cards and grade yourself; cards follow the same forgetting curve as topics. Rating a card also counts as reviewing its topic (once a day). Practice questions give instant right/wrong with the explanation.

## 10. Changes to check

- **Canvas vs syllabus.** This needs no AI; it's deterministic matching:
  - Titles are normalized: "HW", "Homework #" and "hw11" all match, and abbreviations are expanded.
  - Numbers must agree: Homework 6 never pairs with Homework 7.
  - Type and date closeness add to the score.
- **What happens to each pair:**
  - **Clear duplicate** (same date, strong match): merged automatically. The syllabus version stays and is linked to Canvas.
  - **Unclear duplicate:** you choose "Same deadline, keep one" or "They're different".
  - **Different dates:** "Use Canvas date", "Keep my date", or "They're different".
  - **Different weights:** pick one.
- **Not asked twice.** A choice you've made isn't asked again. Items whose data changed since are marked out of date.
- **Announcements.** Paste an email or Canvas announcement. It finds:
  - moved dates, new times, cancellations, new items, new weights and room changes
- **Every change is checked in code before you see it:**
  - its quote must really be in the message
  - the deadline must match one of yours
  - the new date must be written in the message (or a weekday in the next two weeks)
- **Without AI.** A rule-based reader handles announcements when the AI is unavailable.
- **You decide.** Nothing changes until you pick an option. New items ask which course they belong to. Changes are mirrored to Google Calendar if that's connected.

## 11. Calendar sync

- **Google Calendar.**
  - Connect with Google and push your deadlines.
  - Edits and deletes stay in sync.
  - Re-sync everything, or disconnect.
- **Apple Calendar, Outlook, or any calendar app.**
  - A private subscription link (`.ics`) that refreshes on its own.
  - "Make a new link" cuts off the old one.
  - The link is looked up by a keyed hash and never stored in plain text.
- **Canvas.** See section 2.

## 12. Paige, the assistant

- **Paige** is an animated paper-page character. She lives in the corner of every page, greets you with what's due soon, and reacts when you finish things.
- **Ask Paige anything about your semester.** For example: "What should I do tonight?", "When is my next exam?", "How heavy is next week?".
- **She works from your real data**, through 11 tools:
  - courses, deadlines, week load, crunches, priorities, start dates
  - the tonight plan and the study schedule
  - grades, grade what-if and grade forecast — only if you've allowed the AI to see grades
- **She never invents dates or grades.** Every date and percentage in an answer is checked against the tool results. A bad answer gets one repair attempt, then an answer built straight from the data.
- Grade questions are answered on the server when the AI isn't allowed to see grades.

## 13. Limits that keep it free

- **Uploads:** one at a time, at most 2 in progress and 20 a day.
- **Daily caps** on questions, study sheets, announcement checks (20 a day) and notes for flashcards (10 a day).
- **When AI quota runs out:**
  - AI calls pause for 5 minutes.
  - Gemini falls back to Groq, then to the rule-based readers.
  - A clear notice is shown.
- **Free hosting caveats:**
  - Uploaded PDFs are temporary, since Render's free disk resets. Extracted deadlines are safe in the database.
  - The first load after the backend has been idle is slow.

## 14. Under the hood

- **Backend:** FastAPI, SQLAlchemy 2, Pydantic v2. SQLite locally and Neon Postgres in production. New columns are added automatically on startup.
- **Frontend:** Next.js 14 and Tailwind.
  - The design system is a "highlighter planner": ink, paper, rule lines, highlighter yellow, red pen and pen blue.
  - Fonts are Big Shoulders Display and Hanken Grotesk.
- **AI:** one provider interface (Gemini, then Groq). Every answer is validated against a schema.
- **Tests:** 225 backend tests, using a fake AI provider. There's also an extraction eval set of 3 hand-labelled syllabi, run offline or live.
- **Logo:** `brand/logo-icon.png` (1024×1024) and `brand/logo-wordmark.png`, both with transparent backgrounds. The source is `frontend/src/app/icon.svg`.

### Possible next step
- **UTD Coursebook and UTD Trends integration.**
  - The Nebula Labs API (free key) has every section with its professor, meeting times and a `syllabus_uri`. UTD requires each syllabus to be public in CourseBook (UTDPP1111).
  - A student could pick "CS 3345.001, Spring 2027" and have the syllabus fetched and read automatically.
