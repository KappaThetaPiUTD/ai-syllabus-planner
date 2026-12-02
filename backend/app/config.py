from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BASE_DIR / ".env", extra="ignore")

    secret_key: str = "dev-secret-change-me"
    access_token_minutes: int = 60 * 24 * 7
    database_url: str = f"sqlite:///{BASE_DIR / 'syllabus.db'}"
    frontend_url: str = "http://localhost:3000"
    upload_dir: Path = BASE_DIR / "uploads"

    # Free AI providers (tried in this order)
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash"
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    # Optional paid provider
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-opus-5-5"

    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/google/callback"
    default_timezone: str = "America/Chicago"

    # Public URL of this backend, used in calendar feed links. Blank = work it out from the request.
    public_api_url: str = ""

    # Encrypts stored secrets (OAuth tokens, Canvas feed URL). Any long random string; comma-separate
    # several to rotate (first one encrypts). Falls back to a key derived from SECRET_KEY.
    encryption_key: str = ""
    # Local development only: print password-reset emails to the console when SMTP isn't set up.
    dev_print_emails: bool = False

    # Password-reset emails over SMTP. Free option: a team Gmail + an App Password
    # (Google Account -> Security -> 2-Step Verification -> App passwords).
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    mail_from: str = ""  # defaults to smtp_user

    # Upload + free-tier AI guard rails
    max_upload_mb: int = 10  # Gemini accepts inline PDFs up to ~20 MB once base64-encoded
    max_pdf_pages: int = 60
    uploads_per_day: int = 20  # per student
    questions_per_day: int = 60  # assistant questions per student
    study_sheets_per_day: int = 10
    messages_per_day: int = 20  # announcements checked for changes, per student
    materials_per_day: int = 10  # flashcard/practice sets made from notes, per student
    # Extracted values the AI is less sure about than this go to the student's review queue.
    review_confidence_threshold: float = 0.75
    # Who may open the admin dashboard (comma-separated emails). It shows anonymous accuracy numbers only.
    admin_emails: str = ""

    @property
    def email_enabled(self) -> bool:
        return bool(self.smtp_user and self.smtp_password)

    @property
    def ai_enabled(self) -> bool:
        return bool(self.gemini_api_key or self.groq_api_key or self.anthropic_api_key)

    @property
    def google_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)


@lru_cache
def get_settings() -> Settings:
    return Settings()
