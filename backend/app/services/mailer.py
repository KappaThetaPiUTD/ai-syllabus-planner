"""Send email over SMTP (free: a team Gmail account with an App Password)."""
from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage

from ..config import get_settings

log = logging.getLogger(__name__)
settings = get_settings()


def send(to: str, subject: str, text: str, html: str | None = None) -> None:
    if not settings.email_enabled:
        # Local development without SMTP: print the message so the link can still be used.
        log.warning("Email not configured; would send to %s:\n%s\n%s", to, subject, text)
        return
    msg = EmailMessage()
    msg["From"] = settings.mail_from or settings.smtp_user
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as s:
        s.starttls()
        s.login(settings.smtp_user, settings.smtp_password)
        s.send_message(msg)
