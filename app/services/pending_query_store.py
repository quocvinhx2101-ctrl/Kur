import json
from datetime import datetime, timedelta

from app.core.config import load_settings
from app.services.sqlite_store import get_connection


def create_pending_request(request_id: str, user_id: str, thread_id: str, question: str, sql_text: str, validation_summary: str = ""):
    ttl_seconds = int(load_settings().get("pending_ttl_seconds", 1800))
    now = datetime.utcnow()
    expires_at = now + timedelta(seconds=ttl_seconds)
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO pending_queries (request_id, user_id, thread_id, question, sql_text, status, validation_summary, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, ?)
            """,
            (request_id, user_id, thread_id, question, sql_text, validation_summary, now.isoformat(), expires_at.isoformat()),
        )


def get_pending_request(request_id: str, user_id: str) -> dict | None:
    _expire_old_requests()
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT request_id, user_id, thread_id, question, sql_text, status, validation_summary, created_at, expires_at
            FROM pending_queries
            WHERE request_id = ? AND user_id = ?
            """,
            (request_id, user_id),
        ).fetchone()
    return dict(row) if row else None


def mark_request_status(request_id: str, user_id: str, status: str):
    with get_connection() as conn:
        conn.execute(
            "UPDATE pending_queries SET status = ? WHERE request_id = ? AND user_id = ?",
            (status, request_id, user_id),
        )


def mark_request_status_if_current(request_id: str, user_id: str, current: str, target: str) -> bool:
    with get_connection() as conn:
        cursor = conn.execute(
            "UPDATE pending_queries SET status = ? WHERE request_id = ? AND user_id = ? AND status = ?",
            (target, request_id, user_id, current),
        )
    return cursor.rowcount > 0


def save_execution_result(request_id: str, user_id: str, thread_id: str, result: dict):
    with get_connection() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO execution_results (request_id, user_id, thread_id, result_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (request_id, user_id, thread_id, json.dumps(result, default=str), datetime.utcnow().isoformat()),
        )


def get_execution_result(request_id: str, user_id: str) -> dict | None:
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT result_json
            FROM execution_results
            WHERE request_id = ? AND user_id = ?
            """,
            (request_id, user_id),
        ).fetchone()
    if not row:
        return None
    try:
        return json.loads(row["result_json"])
    except Exception:
        return None


def _expire_old_requests():
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE pending_queries
            SET status = 'expired'
            WHERE status = 'pending' AND expires_at < ?
            """,
            (datetime.utcnow().isoformat(),),
        )
