import pytest

from app import issues_api
from app.config import settings

# Three question/answer pairs: the answers sit at positions 1, 3 and 5.
HISTORY = [
    {"role": "user", "content": "Q1"}, {"role": "assistant", "content": "A1"},
    {"role": "user", "content": "Q2"}, {"role": "assistant", "content": "A2"},
    {"role": "user", "content": "Q3"}, {"role": "assistant", "content": "A3"},
]


@pytest.fixture()
def convo(client, headers, monkeypatch):
    monkeypatch.setattr(issues_api, "_history", lambda thread_id: HISTORY)   # no Gemini call
    return client.post("/threads", headers=headers("alice")).json()["thread_id"]


def _raise(client, headers, thread, idx=1):
    return client.post(
        "/issues",
        json={"thread_id": thread, "message_index": idx, "note": ""},
        headers=headers("alice"),
    )


def test_a_new_issue_sends_exactly_one_email(client, headers, convo, monkeypatch):
    sent = []
    monkeypatch.setattr(issues_api, "send_issue_email", lambda issue: sent.append(issue["id"]) or "outbox")

    first = _raise(client, headers, convo).json()
    second = _raise(client, headers, convo).json()

    assert first["emailed"] is True
    assert second["existing"] is True
    assert sent == [first["issue"]["id"]]          # one email, not two


def test_a_mail_failure_keeps_the_issue_and_is_retried_on_the_next_click(client, headers, convo, monkeypatch):
    calls = {"n": 0}

    def flaky(issue):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("smtp is down")
        return "outbox"

    monkeypatch.setattr(issues_api, "send_issue_email", flaky)

    first = _raise(client, headers, convo)
    assert first.status_code == 200                      # the user is not shown a failure
    assert first.json()["emailed"] is False
    assert first.json()["issue"]["emailed_at"] is None   # and the gap is recorded

    second = _raise(client, headers, convo)
    assert second.json()["emailed"] is True              # the retry worked
    assert calls["n"] == 2

    _raise(client, headers, convo)
    assert calls["n"] == 2                               # sent now, so no further attempts


def test_rate_limit_blocks_new_issues_but_not_repeat_clicks(client, headers, convo, monkeypatch):
    monkeypatch.setattr(issues_api, "send_issue_email", lambda issue: "outbox")
    monkeypatch.setattr(settings, "max_issues_per_hour", 2)

    assert _raise(client, headers, convo, idx=1).status_code == 200
    assert _raise(client, headers, convo, idx=3).status_code == 200
    assert _raise(client, headers, convo, idx=5).status_code == 429   # the third new issue is blocked
    assert _raise(client, headers, convo, idx=1).status_code == 200   # an existing one still works
