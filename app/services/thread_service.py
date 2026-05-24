import json
from datetime import datetime

from app.services.sqlite_store import get_connection


def create_thread(thread_id: str, user_id: str, title: str):
    now = datetime.utcnow().isoformat()
    with get_connection() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO threads (thread_id, user_id, title, status, clarification_question, state_json, created_at, updated_at)
            VALUES (?, ?, ?, 'active', '', '{}', ?, ?)
            """,
            (thread_id, user_id, title[:120] or "New chat", now, now),
        )


def update_thread_state(thread_id: str, **kwargs):
    with get_connection() as conn:
        row = conn.execute("SELECT state_json FROM threads WHERE thread_id = ?", (thread_id,)).fetchone()
        current = json.loads(row["state_json"]) if row and row["state_json"] else {}
        current.update(kwargs)
        conn.execute(
            """
            UPDATE threads
            SET state_json = ?, updated_at = ?, clarification_question = ?, status = ?
            WHERE thread_id = ?
            """,
            (
                json.dumps(current),
                datetime.utcnow().isoformat(),
                current.get("clarification_question", ""),
                current.get("status", "active"),
                thread_id,
            ),
        )


def get_thread_state(thread_id: str, user_id: str) -> dict:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT thread_id, title, clarification_question, state_json FROM threads WHERE thread_id = ? AND user_id = ?",
            (thread_id, user_id),
        ).fetchone()
    if not row:
        return {}
    return {
        "thread_id": row["thread_id"],
        "title": row["title"],
        "clarification_question": row["clarification_question"],
        **(json.loads(row["state_json"]) if row["state_json"] else {}),
    }


def save_message(thread_id: str, role: str, content: str, metadata: dict | None = None, user_id: str | None = None):
    now = datetime.utcnow().isoformat()
    with get_connection() as conn:
        if user_id:
            owner = conn.execute(
                "SELECT 1 FROM threads WHERE thread_id = ? AND user_id = ?",
                (thread_id, user_id),
            ).fetchone()
            if not owner:
                return
        conn.execute(
            """
            INSERT INTO messages (thread_id, role, content, metadata_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (thread_id, role, content, json.dumps(metadata or {}, default=str), now),
        )
        conn.execute(
            "UPDATE threads SET updated_at = ? WHERE thread_id = ?",
            (now, thread_id),
        )


def list_threads(user_id: str, limit: int = 30) -> list[dict]:
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT thread_id, title, updated_at
            FROM threads
            WHERE user_id = ?
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (user_id, max(1, min(limit, 100))),
        ).fetchall()
    return [dict(row) for row in rows]


def get_messages(thread_id: str, user_id: str, limit: int = 50) -> list[dict]:
    with get_connection() as conn:
        exists = conn.execute(
            "SELECT 1 FROM threads WHERE thread_id = ? AND user_id = ?",
            (thread_id, user_id),
        ).fetchone()
        if not exists:
            return []
        rows = conn.execute(
            """
            SELECT role, content, metadata_json, created_at
            FROM messages
            WHERE thread_id = ?
            ORDER BY id ASC
            LIMIT ?
            """,
            (thread_id, max(1, min(limit, 200))),
        ).fetchall()
    items = []
    for row in rows:
        items.append(
            {
                "role": row["role"],
                "content": row["content"],
                "metadata": json.loads(row["metadata_json"]) if row["metadata_json"] else {},
                "created_at": row["created_at"],
            }
        )
    return items
