"""Two small helpers for keeping Gemini usage under control:

1. RateLimiter        - caps how often ONE user may ask questions.
2. quota helpers      - recognise Gemini's "quota exceeded" error and turn it into a friendly message.

The limiter lives in memory. That is fine for one server. With several servers each would
count separately, and you would move the counters to a shared store such as Redis.
"""

import math
import re
import threading
import time
from collections import defaultdict, deque


class RateLimiter:
    """Sliding window: at most `limit` hits per `window_seconds`, counted per key (a username)."""

    def __init__(self):
        self._hits = defaultdict(deque)  # key -> timestamps of recent allowed hits
        self._lock = (
            threading.Lock()
        )  # FastAPI runs sync endpoints in several threads at once

    def hit(self, key, limit, window_seconds, now=None):
        """Record one request if allowed. Returns (allowed, seconds_to_wait)."""
        now = (
            time.monotonic() if now is None else now
        )  # monotonic: unaffected by clock changes
        with self._lock:
            recent = self._hits[key]
            # Forget hits that have slid out of the window.
            while recent and now - recent[0] >= window_seconds:
                recent.popleft()
            if len(recent) >= limit:
                wait = window_seconds - (
                    now - recent[0]
                )  # until the oldest hit expires
                return False, max(1, math.ceil(wait))
            recent.append(now)
            return True, 0

    def reset(self):
        with self._lock:
            self._hits.clear()


chat_limiter = RateLimiter()  # one shared instance for the whole app


# ------------------------------------------------------------------ Gemini quota errors
def _error_chain(exc):
    """The exception and the exceptions that caused it (LangChain wraps Google's error)."""
    seen = set()
    while exc is not None and id(exc) not in seen and len(seen) < 6:
        seen.add(id(exc))
        yield exc
        exc = exc.__cause__ or exc.__context__


def is_quota_error(exc):
    """True if Gemini rejected the call because the quota or rate limit was exceeded."""
    for e in _error_chain(exc):
        if getattr(e, "code", None) == 429 or getattr(e, "status_code", None) == 429:
            return True
        if "ratelimit" in type(e).__name__.lower():
            return True
        text = str(e)
        if (
            "RESOURCE_EXHAUSTED" in text
            or "exceeded your current quota" in text.lower()
        ):
            return True
    return False


def retry_after_seconds(exc):
    """Seconds Gemini says to wait ("Please retry in 31.86s"), rounded up, or None."""
    for e in _error_chain(exc):
        text = str(e)
        match = re.search(
            r"retry in (\d+(?:\.\d+)?)\s*s", text, re.IGNORECASE
        ) or re.search(r"retryDelay\W+(\d+(?:\.\d+)?)s", text)
        if match:
            return math.ceil(float(match.group(1)))
    return None


def friendly_quota_message(exc):
    # The leading warning sign lets the UI recognise "this is a notice, not an answer".
    wait = retry_after_seconds(exc)
    if wait is None:
        return "⚠️ The assistant is busy right now (the AI service is at its limit). Please try again in a minute."
    if wait > 120:
        return "⚠️ The assistant has reached its usage limit for now. Please try again later."
    return (
        f"⚠️ The assistant is busy right now. Please try again in about {wait} seconds."
    )
