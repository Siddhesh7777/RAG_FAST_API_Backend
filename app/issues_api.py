"""Endpoints for feedback and for escalating an answer to the ops team."""

import logging
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import issues as issues_db
from app.auth import current_user

# Reused from Day 4: read a conversation's messages, and the "is this my thread?" check.
from app.chat_api import _history, _owned_or_404
from app.config import settings
from app.notify import send_issue_email

logger = logging.getLogger(__name__)
router = APIRouter(tags=["issues"])


class FeedbackRequest(BaseModel):
    thread_id: str
    message_index: int = Field(ge=0)  # position of the answer in the conversation
    rating: Literal["up", "down"]
    comment: str = Field(default="", max_length=500)


class IssueRequest(BaseModel):
    thread_id: str
    message_index: int = Field(ge=0)
    note: str = Field(default="", max_length=1000)


class StatusUpdate(BaseModel):
    status: Literal["open", "in_progress", "resolved"]


def require_staff(user: dict = Depends(current_user)) -> dict:
    """HR and admins handle issues. Employees only see their own."""
    if user["role"] not in ("hr", "admin"):
        raise HTTPException(status_code=403, detail="Staff only")
    return user


def _question_and_answer(thread_id: str, message_index: int):
    """Read the question and the answer from the SERVER's saved conversation.

    The client sends only a position. It cannot send (or fake) the text, so an issue
    always shows what the bot really said.
    """
    messages = _history(thread_id)
    if message_index >= len(messages) or messages[message_index]["role"] != "assistant":
        raise HTTPException(
            status_code=400, detail="That is not an answer in this conversation"
        )
    question = next(
        (
            m["content"]
            for m in reversed(messages[:message_index])
            if m["role"] == "user"
        ),
        "",
    )
    return question[:2000], messages[message_index]["content"][:4000]


@router.post("/feedback")
def give_feedback(req: FeedbackRequest, user: dict = Depends(current_user)):
    _owned_or_404(req.thread_id, user)  # only on your own conversations
    _question_and_answer(
        req.thread_id, req.message_index
    )  # must point at a real answer
    issues_db.save_feedback(
        req.thread_id, req.message_index, user["username"], req.rating, req.comment
    )
    return {"ok": True}


@router.post("/issues")
def raise_issue(req: IssueRequest, user: dict = Depends(current_user)):
    _owned_or_404(req.thread_id, user)
    question, answer = _question_and_answer(req.thread_id, req.message_index)

    # Rate limit: stops one user from flooding the ops team. Re-clicking an answer that
    # is already reported creates nothing new, so it is never blocked.
    already = issues_db.get_issue_for_answer(req.thread_id, req.message_index)
    if (
        already is None
        and issues_db.count_recent(user["username"], 60) >= settings.max_issues_per_hour
    ):
        raise HTTPException(
            status_code=429,
            detail="Too many issues raised recently. Please try again later.",
        )

    issue, created = issues_db.create_issue(
        user["username"], req.thread_id, req.message_index, question, answer, req.note
    )

    # Email once. If an earlier email failed (emailed_at is empty), a later click retries it.
    emailed = bool(issue.get("emailed_at"))
    if created or not emailed:
        try:
            send_issue_email(issue)
            issue = issues_db.mark_emailed(issue["id"])
            emailed = True
        except Exception:
            # A mail problem must never lose the issue: it is already saved.
            logger.exception("issue email failed id=%s", issue["id"])

    # Log ids only, never the question text.
    logger.info(
        "issue %s id=%s by=%s emailed=%s",
        "created" if created else "already exists",
        issue["id"],
        user["username"],
        emailed,
    )
    return {"issue": issue, "existing": not created, "emailed": emailed}


@router.get("/issues/mine")
def my_issues(user: dict = Depends(current_user)):
    return {"issues": issues_db.list_issues_for(user["username"])}


@router.get("/issues")
def all_issues(status: Optional[str] = None, user: dict = Depends(require_staff)):
    if status is not None and status not in issues_db.STATUSES:
        raise HTTPException(status_code=422, detail="Unknown status")
    return {"issues": issues_db.list_issues(status)}


@router.patch("/issues/{issue_id}")
def update_issue(
    issue_id: int, body: StatusUpdate, user: dict = Depends(require_staff)
):
    if issues_db.get_issue(issue_id) is None:
        raise HTTPException(status_code=404, detail="Issue not found")
    return {"issue": issues_db.set_status(issue_id, body.status)}
