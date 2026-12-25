import pytest
from langchain_core.messages import AIMessageChunk

from app import chat_api
from app.config import settings
from app.limits import chat_limiter


class FakeGraph:
    """Stands in for the LangGraph agent, so no Gemini call happens."""

    def stream(self, *args, **kwargs):
        yield AIMessageChunk(content="You get 18 days [1]."), {"langgraph_node": "chat"}


@pytest.fixture()
def ask(client, headers, monkeypatch):
    monkeypatch.setattr(chat_api, "graph", FakeGraph())
    chat_limiter.reset()
    auth = headers("alice")
    thread_id = client.post("/threads", headers=auth).json()["thread_id"]

    def _ask():
        return client.post(
            "/chat",
            json={"thread_id": thread_id, "message": "How many leave days do I get?"},
            headers=auth,
        )

    yield _ask
    chat_limiter.reset()


def test_chat_returns_an_answer(ask):
    r = ask()
    assert r.status_code == 200
    assert r.text == "You get 18 days [1]."


def test_chat_limit_returns_429(ask, monkeypatch):
    monkeypatch.setattr(settings, "chat_limit_per_minute", 2)
    assert ask().status_code == 200
    assert ask().status_code == 200
    r = ask()
    assert r.status_code == 429
    assert "Retry-After" in r.headers
