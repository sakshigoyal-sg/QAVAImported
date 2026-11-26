"""Gmail SMTP notification sender (2026-11-25).

Used today for one thing: emailing Shailesh whenever the marketing homepage's
lead form captures a work email (see app.py::marketing_lead_capture). Deliberately
narrow — not a general outbound-email layer, since this app has no other place
that needs to send mail yet.

Needs GMAIL_USER + GMAIL_APP_PASSWORD in .env (a Gmail "App Password", not the
account password — generate one at https://myaccount.google.com/apppasswords,
requires 2-Step Verification). Both unset = notifications are silently skipped
(best-effort, same posture as this codebase's other optional notification paths
such as core.cost_tracker_store's persistence failures) so a missing credential
never blocks the lead itself from being stored.
"""
import logging
import os
import smtplib
from email.mime.text import MIMEText

logger = logging.getLogger(__name__)

_SMTP_HOST = "smtp.gmail.com"
_SMTP_PORT = 587


def send_gmail_notification(subject: str, body: str) -> bool:
    """Best-effort: returns True only on a confirmed send, never raises."""
    user = os.environ.get("GMAIL_USER", "").strip()
    app_password = os.environ.get("GMAIL_APP_PASSWORD", "").strip()
    if not user or not app_password:
        logger.info("mailer: GMAIL_USER/GMAIL_APP_PASSWORD not set, skipping notification")
        return False
    to_addr = os.environ.get("MARKETING_LEAD_NOTIFY_TO", "").strip() or user

    msg = MIMEText(body)
    msg["Subject"] = subject
    msg["From"] = user
    msg["To"] = to_addr

    try:
        with smtplib.SMTP(_SMTP_HOST, _SMTP_PORT, timeout=15) as server:
            server.starttls()
            server.login(user, app_password)
            server.sendmail(user, [to_addr], msg.as_string())
        return True
    except Exception:
        logger.exception("mailer: Gmail notification send failed")
        return False
