import pytest

from app import issues as issues_db
from app import issues_api

# A fake saved conversation: index 0 is the question, index 1 is the bot's answer.
FAKE_HISTORY = [
    {"role": "user", "content": "What is the pet policy?"},
    {"role": "assistant", "content": "I couldn't find that in the company documents."},
]


@pytest.fixture()
def convo(client, headers, monkeypatch):
    # No Gemini call: the saved history is replaced by the fake one above.
    monkeypatch.setattr(issues_api, "_history", lambda thread_id: FAKE_HISTORY)
    return client.post("/threads", headers=headers("alice")).json()["thread_id"]


def _fb(client, headers, who, thread, idx=1, rating="up"):
    return client.post(
        "/feedback",
        json={"thread_id": thread, "message_index": idx, "rating": rating},
        headers=headers(who),
    )


def _issue(client, headers, who, thread, idx=1, note=""):
    return client.post(
        "/issues",
        json={"thread_id": thread, "message_index": idx, "note": note},
        headers=headers(who),
    )


def test_feedback_and_issues_require_login(client):
    body = {"thread_id": "x", "message_index": 1, "rating": "up"}
    assert client.post("/feedback", json=body).status_code == 401
    assert client.post("/issues", json={"thread_id": "x", "message_index": 1}).status_code == 401
    assert client.get("/issues/mine").status_code == 401


def test_cannot_rate_or_report_someone_elses_conversation(client, headers, convo):
    assert _fb(client, headers, "bob", convo).status_code == 404
    assert _issue(client, headers, "bob", convo).status_code == 404


def test_feedback_must_point_at_a_real_answer(client, headers, convo):
    assert _fb(client, headers, "alice", convo, idx=0).status_code == 400   # that is a question
    assert _fb(client, headers, "alice", convo, idx=9).status_code == 400   # does not exist


def test_invalid_rating_is_rejected(client, headers, convo):
    assert _fb(client, headers, "alice", convo, rating="meh").status_code == 422


def test_second_vote_replaces_the_first(client, headers, convo):
    assert _fb(client, headers, "alice", convo, rating="up").status_code == 200
    assert _fb(client, headers, "alice", convo, rating="down").status_code == 200
    rows = issues_db.feedback_for(convo)
    assert len(rows) == 1
    assert rows[0]["rating"] == "down"


def test_issue_text_comes_from_the_server_not_the_client(client, headers, convo):
    r = _issue(client, headers, "alice", convo, note="please add this policy")
    assert r.status_code == 200
    issue = r.json()["issue"]
    assert issue["question"] == "What is the pet policy?"
    assert issue["answer"].startswith("I couldn't find")
    assert issue["status"] == "open"
    assert r.json()["existing"] is False


def test_raising_the_same_answer_twice_returns_the_same_issue(client, headers, convo):
    first = _issue(client, headers, "alice", convo).json()
    second = _issue(client, headers, "alice", convo).json()
    assert second["existing"] is True
    assert second["issue"]["id"] == first["issue"]["id"]


def test_my_issues_shows_only_my_own(client, headers, convo):
    _issue(client, headers, "alice", convo)
    assert len(client.get("/issues/mine", headers=headers("alice")).json()["issues"]) == 1
    assert client.get("/issues/mine", headers=headers("bob")).json()["issues"] == []


def test_only_staff_can_list_all_issues(client, headers, convo):
    _issue(client, headers, "alice", convo)
    assert client.get("/issues", headers=headers("alice")).status_code == 403
    assert len(client.get("/issues", headers=headers("hannah")).json()["issues"]) == 1
    assert len(client.get("/issues", headers=headers("root")).json()["issues"]) == 1
    assert client.get("/issues?status=banana", headers=headers("hannah")).status_code == 422


def test_only_staff_can_change_status(client, headers, convo):
    issue_id = _issue(client, headers, "alice", convo).json()["issue"]["id"]
    url = f"/issues/{issue_id}"
    assert client.patch(url, json={"status": "resolved"}, headers=headers("alice")).status_code == 403
    r = client.patch(url, json={"status": "resolved"}, headers=headers("hannah"))
    assert r.status_code == 200
    assert r.json()["issue"]["status"] == "resolved"
    assert client.patch(url, json={"status": "banana"}, headers=headers("hannah")).status_code == 422
    assert client.patch("/issues/9999", json={"status": "open"}, headers=headers("hannah")).status_code == 404
