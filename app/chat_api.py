import logging
import time

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from pydantic import BaseModel, Field

from app.agent import graph
from app.auth import current_user
from app.config import settings
from app.limits import chat_limiter, friendly_quota_message, is_quota_error
from app.rag import extract_text
from app.threads import (
    DEFAULT_TITLE,
    create_thread,
    get_owned_thread,
    list_threads,
    set_title,
)
from app.users import visibility_for

logger = logging.getLogger(__name__)
router = APIRouter(tags=["chat"])


class ChatRequest(BaseModel):
    thread_id: str
    message: str = Field(min_length=1, max_length=4000)


def _owned_or_404(thread_id: str, user: dict) -> dict:
    thread = get_owned_thread(thread_id, user["username"])
    if thread is None:
        raise HTTPException(status_code=404, detail="Thread not found")
    return thread


def _history(thread_id: str) -> list:
    state = graph.get_state({"configurable": {"thread_id": thread_id}})
    messages = state.values.get("messages", []) if state and state.values else []
    out = []
    for m in messages:
        if isinstance(m, HumanMessage):
            out.append({"role": "user", "content": extract_text(m.content)})
        elif isinstance(m, AIMessage):
            text = extract_text(m.content).strip()
            if text:
                out.append({"role": "assistant", "content": text})
    return out


@router.post("/threads")
def new_thread(user: dict = Depends(current_user)):
    return create_thread(user["username"])


@router.get("/threads")
def my_threads(user: dict = Depends(current_user)):
    return list_threads(user["username"])


@router.get("/threads/{thread_id}/messages")
def thread_messages(thread_id: str, user: dict = Depends(current_user)):
    _owned_or_404(thread_id, user)
    return _history(thread_id)


@router.post("/chat")
def chat(req: ChatRequest, user: dict = Depends(current_user)):
    thread = _owned_or_404(req.thread_id, user)

    # Per-user limit. It sits AFTER the ownership check on purpose: a bad request (wrong
    # thread, empty message) never reaches Gemini, so it should not use up the allowance.
    # The answer is a real HTTP 429 with a Retry-After header, sent BEFORE streaming starts.
    # A limit of 0 turns the limiter off (handy for local development).
    if settings.chat_limit_per_minute > 0:
        allowed, wait = chat_limiter.hit(
            user["username"], settings.chat_limit_per_minute, 60
        )
        if not allowed:
            logger.warning("chat rate limit user=%s", user["username"])
            raise HTTPException(
                status_code=429,
                detail=f"You're asking too quickly. Please wait {wait} seconds and try again.",
                headers={"Retry-After": str(wait)},
            )

    config = {
        "configurable": {
            "thread_id": req.thread_id,
            "username": user["username"],
            "visibility": visibility_for(user["role"]),
        },
        "metadata": {"thread_id": req.thread_id},
        # If you use tracing, keep your callbacks line here, for example:
        # "callbacks": get_callbacks(),
    }

    if thread["title"] == DEFAULT_TITLE:
        set_title(req.thread_id, req.message[:60])

    logger.info(
        "chat start user=%s thread=%s question_chars=%d",
        user["username"],
        req.thread_id,
        len(req.message),
    )

    def token_stream():
        start = time.perf_counter()
        sent_text = False
        try:
            events = graph.stream(
                {"messages": [HumanMessage(content=req.message)]},
                config=config,
                stream_mode="messages",
            )
            for chunk, meta in events:
                if (
                    isinstance(chunk, AIMessageChunk)
                    and chunk.content
                    and meta.get("langgraph_node") == "chat"
                ):
                    text = extract_text(chunk.content)
                    if text:
                        sent_text = True
                        yield text
        except Exception as e:
            # Once streaming has started the HTTP status (200) is already sent, so a failure
            # here can only be reported as text inside the stream.
            gap = "\n\n" if sent_text else ""
            if is_quota_error(e):
                logger.warning(
                    "gemini quota exceeded user=%s thread=%s",
                    user["username"],
                    req.thread_id,
                )
                yield gap + friendly_quota_message(e)
            else:
                logger.exception(
                    "chat failed user=%s thread=%s", user["username"], req.thread_id
                )
                yield gap + "⚠️ Sorry, something went wrong. Please try again."
        finally:
            logger.info(
                "chat done user=%s thread=%s seconds=%.1f",
                user["username"],
                req.thread_id,
                time.perf_counter() - start,
            )

    return StreamingResponse(token_stream(), media_type="text/plain")
