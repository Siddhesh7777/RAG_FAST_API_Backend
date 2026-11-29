import pytest

from app import notify
from app.config import settings

ISSUE = {
    "id": 7,
    "username": "alice",
    "question": "What is the\npet   policy?",
    "answer": "SECRET BOT ANSWER",
    "note": "please add this",
}


def test_email_has_the_essentials_but_not_the_bot_answer():
    msg = notify.build_message(ISSUE)
    body = msg.get_content()
    assert "#7" in msg["Subject"]
    assert msg["To"] == settings.ops_email
    assert "What is the pet policy?" in body      # line breaks and extra spaces collapsed
    assert "please add this" in body
    assert "SECRET BOT ANSWER" not in body         # the answer stays inside the app


def test_long_questions_are_truncated():
    msg = notify.build_message({**ISSUE, "question": "x" * 5000})
    assert "x" * (notify.MAX_QUESTION_CHARS + 1) not in msg.get_content()


def test_a_hostile_username_cannot_inject_headers():
    msg = notify.build_message({**ISSUE, "username": "alice\nBcc: evil@example.com"})
    assert "\n" not in msg["Subject"]
    assert msg["Bcc"] is None


def test_outbox_mode_never_touches_the_network(monkeypatch):
    monkeypatch.setattr(settings, "email_mode", "outbox")

    def boom(*args, **kwargs):
        raise AssertionError("outbox mode must not open an SMTP connection")

    monkeypatch.setattr(notify.smtplib, "SMTP", boom)
    assert notify.send_issue_email(ISSUE) == "outbox"


def test_smtp_mode_encrypts_logs_in_then_sends(monkeypatch):
    steps = []

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            steps.append(("connect", host, port))

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def starttls(self):
            steps.append("starttls")

        def login(self, user, password):
            steps.append(("login", user))

        def send_message(self, msg):
            steps.append("send")

    monkeypatch.setattr(settings, "email_mode", "smtp")
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "smtp_user", "bot@example.com")
    monkeypatch.setattr(settings, "smtp_password", "not-a-real-password")
    monkeypatch.setattr(notify.smtplib, "SMTP", FakeSMTP)

    assert notify.send_issue_email(ISSUE) == "smtp"
    # TLS must come BEFORE the password is sent.
    assert steps[1:] == ["starttls", ("login", "bot@example.com"), "send"]


def test_smtp_mode_without_settings_fails_clearly(monkeypatch):
    monkeypatch.setattr(settings, "email_mode", "smtp")
    monkeypatch.setattr(settings, "smtp_host", "")
    with pytest.raises(RuntimeError):
        notify.send_issue_email(ISSUE)


def test_unknown_mode_fails_clearly(monkeypatch):
    monkeypatch.setattr(settings, "email_mode", "carrier-pigeon")
    with pytest.raises(RuntimeError):
        notify.send_issue_email(ISSUE)
