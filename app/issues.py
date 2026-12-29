# """Storage for feedback (thumbs up/down) and issues (questions escalated to the ops team).

# Both tables live in the same SQLite file as users and threads.
# """

# import sqlite3
# from contextlib import closing
# from datetime import datetime, timedelta, timezone

# from app.config import settings

# STATUSES = ("open", "in_progress", "resolved")


# def _now():
#     return datetime.now(timezone.utc).isoformat()


# def _connect():
#     conn = sqlite3.connect(settings.users_db_path)
#     conn.row_factory = sqlite3.Row  # rows behave like dictionaries
#     # One rating per answer: UNIQUE(thread_id, message_index) lets a user change their mind.
#     conn.execute("""CREATE TABLE IF NOT EXISTS feedback (
#             id INTEGER PRIMARY KEY AUTOINCREMENT,
#             thread_id TEXT NOT NULL,
#             message_index INTEGER NOT NULL,
#             username TEXT NOT NULL,
#             rating TEXT NOT NULL,
#             comment TEXT NOT NULL DEFAULT '',
#             created_at TEXT NOT NULL,
#             UNIQUE (thread_id, message_index)
#         )""")
#     # One issue per answer: raising the same answer twice returns the existing issue.
#     conn.execute("""CREATE TABLE IF NOT EXISTS issues (
#             id INTEGER PRIMARY KEY AUTOINCREMENT,
#             username TEXT NOT NULL,
#             thread_id TEXT NOT NULL,
#             message_index INTEGER NOT NULL,
#             question TEXT NOT NULL,
#             answer TEXT NOT NULL,
#             note TEXT NOT NULL DEFAULT '',
#             status TEXT NOT NULL DEFAULT 'open',
#             created_at TEXT NOT NULL,
#             updated_at TEXT NOT NULL,
#             emailed_at TEXT,
#             UNIQUE (thread_id, message_index)
#         )""")
#     # A tiny "migration". CREATE TABLE IF NOT EXISTS never changes a table that already
#     # exists, so a database made on Day 6 has no emailed_at column. Add it if missing.
#     columns = {row["name"] for row in conn.execute("PRAGMA table_info(issues)")}
#     if "emailed_at" not in columns:
#         conn.execute("ALTER TABLE issues ADD COLUMN emailed_at TEXT")
#     return conn


# # ---------------------------------------------------------------- feedback
# def save_feedback(thread_id, message_index, username, rating, comment=""):
#     with closing(_connect()) as conn:
#         with conn:
#             # "Upsert": insert, or if this answer already has a rating, replace it.
#             conn.execute(
#                 """INSERT INTO feedback (thread_id, message_index, username, rating, comment, created_at)
#                    VALUES (?, ?, ?, ?, ?, ?)
#                    ON CONFLICT (thread_id, message_index) DO UPDATE SET
#                        rating = excluded.rating,
#                        comment = excluded.comment,
#                        created_at = excluded.created_at""",
#                 (thread_id, message_index, username, rating, comment, _now()),
#             )


# def feedback_for(thread_id):
#     with closing(_connect()) as conn:
#         rows = conn.execute(
#             "SELECT * FROM feedback WHERE thread_id = ? ORDER BY message_index",
#             (thread_id,),
#         ).fetchall()
#     return [dict(r) for r in rows]


# # ------------------------------------------------------------------ issues
# def get_issue(issue_id):
#     with closing(_connect()) as conn:
#         row = conn.execute("SELECT * FROM issues WHERE id = ?", (issue_id,)).fetchone()
#     return dict(row) if row else None


# def get_issue_for_answer(thread_id, message_index):
#     with closing(_connect()) as conn:
#         row = conn.execute(
#             "SELECT * FROM issues WHERE thread_id = ? AND message_index = ?",
#             (thread_id, message_index),
#         ).fetchone()
#     return dict(row) if row else None


# def create_issue(username, thread_id, message_index, question, answer, note=""):
#     """Return (issue, created). created is False when this answer was already reported."""
#     existing = get_issue_for_answer(thread_id, message_index)
#     if existing:
#         return existing, False
#     now = _now()
#     try:
#         with closing(_connect()) as conn:
#             with conn:
#                 cur = conn.execute(
#                     """INSERT INTO issues (username, thread_id, message_index, question, answer,
#                                            note, status, created_at, updated_at)
#                        VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?)""",
#                     (
#                         username,
#                         thread_id,
#                         message_index,
#                         question,
#                         answer,
#                         note,
#                         now,
#                         now,
#                     ),
#                 )
#                 issue_id = cur.lastrowid
#     except sqlite3.IntegrityError:
#         # Two clicks arrived at the same moment and the other one won. Return that one.
#         return get_issue_for_answer(thread_id, message_index), False
#     return get_issue(issue_id), True


# def count_recent(username, minutes=60):
#     """How many issues this user created in the last `minutes` minutes (for the rate limit)."""
#     cutoff = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
#     with closing(_connect()) as conn:
#         row = conn.execute(
#             "SELECT COUNT(*) AS n FROM issues WHERE username = ? AND created_at >= ?",
#             (username, cutoff),
#         ).fetchone()
#     return row["n"]


# def mark_emailed(issue_id):
#     with closing(_connect()) as conn:
#         with conn:
#             conn.execute(
#                 "UPDATE issues SET emailed_at = ? WHERE id = ?", (_now(), issue_id)
#             )
#     return get_issue(issue_id)


# def list_issues(status=None):
#     with closing(_connect()) as conn:
#         if status:
#             rows = conn.execute(
#                 "SELECT * FROM issues WHERE status = ? ORDER BY id DESC", (status,)
#             ).fetchall()
#         else:
#             rows = conn.execute("SELECT * FROM issues ORDER BY id DESC").fetchall()
#     return [dict(r) for r in rows]


# def list_issues_for(username):
#     with closing(_connect()) as conn:
#         rows = conn.execute(
#             "SELECT * FROM issues WHERE username = ? ORDER BY id DESC", (username,)
#         ).fetchall()
#     return [dict(r) for r in rows]


# def set_status(issue_id, status):
#     if status not in STATUSES:
#         raise ValueError(f"status must be one of {STATUSES}")
#     with closing(_connect()) as conn:
#         with conn:
#             conn.execute(
#                 "UPDATE issues SET status = ?, updated_at = ? WHERE id = ?",
#                 (status, _now(), issue_id),
#             )
#     return get_issue(issue_id)
"""Storage for feedback (thumbs up/down) and issues (questions escalated to the ops team).

Both tables live in the same Postgres database as users and threads.
"""

from datetime import datetime, timedelta, timezone

from psycopg.errors import UniqueViolation

from app.db import pool

STATUSES = ("open", "in_progress", "resolved")


def _now():
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------- feedback
def save_feedback(thread_id, message_index, username, rating, comment=""):
    with pool.connection() as conn:
        # "Upsert": insert, or if this answer already has a rating, replace it.
        conn.execute(
            """INSERT INTO feedback (thread_id, message_index, username, rating, comment, created_at)
               VALUES (%s, %s, %s, %s, %s, %s)
               ON CONFLICT (thread_id, message_index) DO UPDATE SET
                   rating = excluded.rating,
                   comment = excluded.comment,
                   created_at = excluded.created_at""",
            (thread_id, message_index, username, rating, comment, _now()),
        )


def feedback_for(thread_id):
    with pool.connection() as conn:
        rows = conn.execute(
            "SELECT * FROM feedback WHERE thread_id = %s ORDER BY message_index",
            (thread_id,),
        ).fetchall()
    return [dict(r) for r in rows]


# ------------------------------------------------------------------ issues
def get_issue(issue_id):
    with pool.connection() as conn:
        row = conn.execute("SELECT * FROM issues WHERE id = %s", (issue_id,)).fetchone()
    return dict(row) if row else None


def get_issue_for_answer(thread_id, message_index):
    with pool.connection() as conn:
        row = conn.execute(
            "SELECT * FROM issues WHERE thread_id = %s AND message_index = %s",
            (thread_id, message_index),
        ).fetchone()
    return dict(row) if row else None


def create_issue(username, thread_id, message_index, question, answer, note=""):
    """Return (issue, created). created is False when this answer was already reported."""
    existing = get_issue_for_answer(thread_id, message_index)
    if existing:
        return existing, False
    now = _now()
    try:
        with pool.connection() as conn:
            cur = conn.execute(
                """INSERT INTO issues (username, thread_id, message_index, question, answer,
                                       note, status, created_at, updated_at)
                   VALUES (%s, %s, %s, %s, %s, %s, 'open', %s, %s) RETURNING id""",
                (username, thread_id, message_index, question, answer, note, now, now),
            )
            issue_id = cur.fetchone()["id"]
    except UniqueViolation:
        # Two clicks arrived at the same moment and the other one won. Return that one.
        return get_issue_for_answer(thread_id, message_index), False
    return get_issue(issue_id), True


def count_recent(username, minutes=60):
    """How many issues this user created in the last `minutes` minutes (for the rate limit)."""
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
    with pool.connection() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM issues WHERE username = %s AND created_at >= %s",
            (username, cutoff),
        ).fetchone()
    return row["n"]


def mark_emailed(issue_id):
    with pool.connection() as conn:
        conn.execute(
            "UPDATE issues SET emailed_at = %s WHERE id = %s", (_now(), issue_id)
        )
    return get_issue(issue_id)


def list_issues(status=None):
    with pool.connection() as conn:
        if status:
            rows = conn.execute(
                "SELECT * FROM issues WHERE status = %s ORDER BY id DESC", (status,)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM issues ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]


def list_issues_for(username):
    with pool.connection() as conn:
        rows = conn.execute(
            "SELECT * FROM issues WHERE username = %s ORDER BY id DESC", (username,)
        ).fetchall()
    return [dict(r) for r in rows]


def set_status(issue_id, status):
    if status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}")
    with pool.connection() as conn:
        conn.execute(
            "UPDATE issues SET status = %s, updated_at = %s WHERE id = %s",
            (status, _now(), issue_id),
        )
    return get_issue(issue_id)
