"""Outgoing email (password reset). Uses SMTP from .env. Without SMTP, the message goes to the server console,
which is acceptable only because SCAR FLOW runs on the owner's own computer."""
import logging
import smtplib
import ssl
from email.message import EmailMessage

from .config import settings

log = logging.getLogger("scarflow.mail")


def send(to: str, subject: str, body: str) -> bool:
    """True if the email was handed to the SMTP server."""
    cfg = settings()
    if not cfg.smtp_enabled:
        log.warning("Email not configured (SMTP_HOST). Message for %s:\n%s\n%s", to, subject, body)
        return False
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = cfg.smtp_from, to, subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=20) as smtp:
            if cfg.smtp_starttls:
                smtp.starttls(context=ssl.create_default_context())
            if cfg.smtp_user:
                smtp.login(cfg.smtp_user, cfg.smtp_password)
            smtp.send_message(msg)
        return True
    except (OSError, smtplib.SMTPException) as e:
        log.error("Email to %s failed: %s", to, e)
        return False
