"""Email notification to the ops team.

Two modes, chosen by EMAIL_MODE in .env:
  outbox (default)  nothing is sent; the email is printed in the log. Safe for demos, tests and CI.
  smtp              a real email is sent through your mail server.
"""

import logging
import smtplib
from email.message import EmailMessage

from app.config import settings

logger = logging.getLogger(__name__)

MAX_QUESTION_CHARS = 200  # the email is a notification, not a copy of the data


def _one_line(text):
    # Collapse newlines and repeated spaces. Headers must be one line: this blocks
    # "header injection", where text smuggles extra headers such as Bcc into an email.
    return " ".join(str(text).split())


def build_message(issue):
    msg = EmailMessage()
    msg["Subject"] = _one_line(
        f"[Kestrel issue #{issue['id']}] Unanswered question from {issue['username']}"
    )
    msg["From"] = settings.email_from
    msg["To"] = settings.ops_email

    question = _one_line(issue["question"])[:MAX_QUESTION_CHARS]
    note = _one_line(issue.get("note", ""))[:MAX_QUESTION_CHARS]
    lines = [
        f"A user could not get a good answer and raised issue #{issue['id']}.",
        "",
        f"Raised by: {issue['username']}",
        f"Question:  {question}",
    ]
    if note:
        lines.append(f"Note:      {note}")
    lines += [
        "",
        "Open the Issues page in the assistant to see the full details and update the status.",
    ]
    # The bot's answer is deliberately NOT included. Details stay inside the app.
    msg.set_content("\n".join(lines))
    return msg


def send_issue_email(issue):
    """Send (or, in outbox mode, log) the notification. Raises on failure."""
    msg = build_message(issue)

    if settings.email_mode == "outbox":
        logger.info(
            "EMAIL (outbox mode, not sent)\nTo: %s\nSubject: %s\n\n%s",
            msg["To"],
            msg["Subject"],
            msg.get_content(),
        )
        return "outbox"

    if settings.email_mode == "smtp":
        if not (settings.smtp_host and settings.smtp_user and settings.smtp_password):
            raise RuntimeError(
                "SMTP is not configured (SMTP_HOST, SMTP_USER, SMTP_PASSWORD)"
            )
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as server:
            server.starttls()  # encrypt the connection first
            server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(msg)
        return "smtp"

    raise RuntimeError(f"Unknown EMAIL_MODE: {settings.email_mode}")
