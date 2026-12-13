"""SMTP e-mail notifications."""
from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

from .config import Settings

log = logging.getLogger(__name__)


def send_email(settings: Settings, subject: str, body: str) -> bool:
    if not settings.smtp_configured:
        return False
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = settings.smtp_from or settings.smtp_user
    msg["To"] = settings.smtp_to
    msg.set_content(body)
    try:
        ctx = ssl.create_default_context()
        if settings.smtp_ssl:
            server: smtplib.SMTP = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, context=ctx, timeout=20)
        else:
            server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20)
        with server:
            if not settings.smtp_ssl and settings.smtp_starttls:
                server.starttls(context=ctx)
            if settings.smtp_user:
                server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(msg)
        log.info("alert email sent", extra={"subject": subject})
        return True
    except (OSError, smtplib.SMTPException) as exc:
        log.error("email send failed", extra={"error": str(exc)})
        return False
