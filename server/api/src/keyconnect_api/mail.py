"""Outgoing mail through the install's one mail server (`KEYCLOAK_SMTP_*`, the same values realm-sync gives
Keycloak). Mail is off when the host or the sender is unset; callers then show the content to the admin instead
(group-administration "New user without email"). `send` never raises: False = not sent (logged without the body,
which may carry a join link)."""

import asyncio
import logging
import smtplib
from email.message import EmailMessage

from .settings import Settings

log = logging.getLogger("keyconnect.mail")


def configured(s: Settings) -> bool:
    return bool(s.smtp_host and s.smtp_from)


def _send(s: Settings, msg: EmailMessage) -> None:
    cls = smtplib.SMTP_SSL if s.smtp_ssl else smtplib.SMTP
    with cls(s.smtp_host, s.smtp_port, timeout=15) as smtp:
        if s.smtp_starttls and not s.smtp_ssl:
            smtp.starttls()
        if s.smtp_auth and s.smtp_user:
            smtp.login(s.smtp_user, s.smtp_password or "")
        smtp.send_message(msg)


async def send(s: Settings, to: str, subject: str, body: str) -> bool:
    if not configured(s):
        return False
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.smtp_from, to, subject
    msg.set_content(body)
    try:
        await asyncio.to_thread(_send, s, msg)
    except (OSError, smtplib.SMTPException) as e:
        log.warning("mail %r not sent: %s", subject, type(e).__name__)
        return False
    return True
