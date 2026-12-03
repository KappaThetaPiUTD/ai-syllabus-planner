"""Send email over SMTP (free: a team Gmail account with an App Password)."""
from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage
from email.utils import formataddr

from ..config import get_settings

log = logging.getLogger(__name__)
settings = get_settings()


def send(to: str, subject: str, text: str, html: str | None = None) -> None:
    if not settings.email_enabled:
        if settings.dev_print_emails:
            # Local development only (DEV_PRINT_EMAILS=1): print so the reset link can be used.
            print(f"[dev email] {subject}\n{text}", flush=True)
        else:
            # Never log the address or body: they hold personal data and a reset token.
            log.warning("Email not sent: SMTP_USER/SMTP_PASSWORD are not set")
        return
    msg = EmailMessage()
    sender = settings.mail_from or settings.smtp_user
    # Inbox shows "Syllasync" as the sender name unless MAIL_FROM already has one ("Name <addr>").
    msg["From"] = sender if "<" in sender else formataddr(("Syllasync", sender))
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as s:
        s.starttls()
        s.login(settings.smtp_user, settings.smtp_password)
        s.send_message(msg)
