"""Outgoing email through the SMTP server configured in the environment (SMTP_* settings)."""
import logging
import smtplib
import ssl
from email.message import EmailMessage

from app.core.config import get_settings
from app.core.exceptions import AppError

log = logging.getLogger("app.mail")


class MailNotConfigured(AppError):
    status_code = 503
    code = "mail_not_configured"


class MailFailed(AppError):
    status_code = 502
    code = "mail_failed"


def send_mail(to: list[str], subject: str, text: str, *, attachments: list[tuple[str, bytes]] = (),
              cc: list[str] = ()) -> None:
    s = get_settings()
    if not s.smtp_host or not s.smtp_from:
        raise MailNotConfigured("Email is not set up on the server (SMTP_HOST and SMTP_FROM)")
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.smtp_from, ", ".join(to), subject
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg.set_content(text)
    for name, data in attachments:
        msg.add_attachment(data, maintype="application", subtype="pdf", filename=name)
    try:
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=30) as smtp:
            if s.smtp_starttls:
                smtp.starttls(context=ssl.create_default_context())
            if s.smtp_username:
                smtp.login(s.smtp_username, s.smtp_password or "")
            smtp.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        log.warning("Sending mail to %d recipient(s) failed: %s", len(to) + len(cc), type(exc).__name__)
        raise MailFailed("The mail server refused or could not be reached") from exc
    log.info("Sent '%s' to %d recipient(s)", subject, len(to) + len(cc))
