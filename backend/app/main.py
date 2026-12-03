import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .database import Base, add_missing_columns, engine
from .security import encrypt_existing, install_log_redaction
from .services import llm
from .routers import admin, assistant, auth, calendars, changes, courses, events, google, grades, insights, materials, planner, review, syllabi

logging.basicConfig(level=logging.INFO)
install_log_redaction()  # no tokens, OAuth codes or feed secrets in logs
settings = get_settings()

Base.metadata.create_all(bind=engine)
add_missing_columns()  # new columns on an existing database (e.g. Neon)
encrypt_existing(engine)  # encrypt secrets stored before encryption existed
from .services.changes import reconcile_everyone  # noqa: E402
reconcile_everyone()  # fold Canvas copies into syllabus deadlines (copies made before auto-merge)
from .services.tidy import tidy_courses  # noqa: E402
tidy_courses()  # term-only course names from Canvas, one spelling per school
from .services.grades import tidy_categories  # noqa: E402
tidy_categories()  # copies made by a seeding race, and extra-credit categories
settings.upload_dir.mkdir(parents=True, exist_ok=True)

app = FastAPI(
    title="Syllasync API",
    description="Upload a syllabus, let AI find the deadlines, review them, and sync to Google Calendar.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url.rstrip("/"), "http://localhost:3000", "http://127.0.0.1:3000"],
    # This project's Vercel deployments (production + preview URLs), e.g.
    # https://ai-syllabus-planner.vercel.app, https://ai-syllabus-planner-git-main-xyz.vercel.app
    # (Not "syllasync*": syllasync.vercel.app belongs to someone else. Any other site URL goes in FRONTEND_URL.)
    allow_origin_regex=r"https://ai-syllabus-planner[a-z0-9-]*\.vercel\.app",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (auth.router, courses.router, syllabi.router, events.router, google.router, assistant.router, calendars.router, insights.router, grades.router, review.router, planner.router, changes.router, materials.router, admin.router):
    app.include_router(r)


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "ai_enabled": settings.ai_enabled,
        "ai_providers": llm.providers(),
        "google_configured": settings.google_enabled,
        # Common deploy mistake: the Google redirect still points at localhost on the live server.
        "google_redirect_ok": not (
            "localhost" in settings.google_redirect_uri and "localhost" not in settings.frontend_url
        ),
        "email_configured": settings.email_enabled,
        # "sqlite" on Render means DATABASE_URL (Neon) isn't set: data is wiped on every restart.
        "database": "postgres" if settings.database_url.startswith("postgres") else "sqlite",
        # Apple/Outlook feed links are built from this; without it they use the request's host.
        "public_api_url_set": bool(settings.public_api_url),
        "limits": {
            "max_upload_mb": settings.max_upload_mb,
            "max_pdf_pages": settings.max_pdf_pages,
            "uploads_per_day": settings.uploads_per_day,
        },
    }
