import json
import os
import subprocess
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests


BASE_URL = os.getenv("BASE_URL", "http://localhost:8000").rstrip("/")
REPORT_DIR = Path(os.getenv("REPORT_DIR", "reports"))
REPORT_PATH = REPORT_DIR / "logic_regression_20_internal.md"
DB_PATH = Path(os.getenv("STATE_DB_PATH", "/app/data/kur_state.db"))
API_CONTAINER = os.getenv("KUR_API_CONTAINER", "kurd-kur-api-1")

ADMIN_USER = os.getenv("ADMIN_USER", "admin")
ADMIN_PASS = os.getenv("ADMIN_PASS", "admin123")
APP_USER = os.getenv("APP_USER", "user")
APP_PASS = os.getenv("APP_PASS", "user123")


@dataclass
class CheckItem:
    name: str
    status: str
    detail: str


@dataclass
class CheckRecorder:
    items: list[CheckItem] = field(default_factory=list)

    def add(self, name: str, status: str, detail: str):
        self.items.append(CheckItem(name=name, status=status, detail=detail))

    @property
    def passed(self) -> int:
        return sum(1 for item in self.items if item.status == "passed")

    @property
    def failed(self) -> int:
        return sum(1 for item in self.items if item.status == "failed")

    @property
    def skipped(self) -> int:
        return sum(1 for item in self.items if item.status == "skipped")


def login(username: str, password: str) -> dict:
    response = requests.post(
        f"{BASE_URL}/api/auth/login",
        json={"username": username, "password": password},
        timeout=30,
    )
    response.raise_for_status()
    return response.json()


def _auth_headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def _ask(headers: dict, question: str, thread_id: str | None = None) -> dict:
    response = requests.post(
        f"{BASE_URL}/api/chat/ask",
        headers=headers,
        json={"question": question, "thread_id": thread_id},
        timeout=180,
    )
    response.raise_for_status()
    return response.json()


def _execute(headers: dict, request_id: str) -> tuple[int, dict | str]:
    response = requests.post(
        f"{BASE_URL}/api/chat/execute",
        headers=headers,
        json={"request_id": request_id},
        timeout=240,
    )
    if response.status_code != 200:
        return response.status_code, response.text
    return response.status_code, response.json()


def _docker_exec_python(code: str) -> tuple[bool, str]:
    try:
        result = subprocess.run(
            ["docker", "exec", API_CONTAINER, "python", "-c", code],
            capture_output=True,
            text=True,
            check=False,
        )
    except Exception as exc:
        return False, str(exc)
    output = (result.stdout or "").strip()
    if result.returncode != 0:
        return False, (result.stderr or output or "unknown error").strip()
    return True, output


def _db_fetchone(sql: str, params: list[Any]) -> tuple[bool, list | None, str]:
    code = (
        "import sqlite3, json; "
        f"sql=json.loads({json.dumps(json.dumps(sql))}); "
        f"params=json.loads({json.dumps(json.dumps(params))}); "
        f"conn=sqlite3.connect('{DB_PATH}'); "
        "cur=conn.execute(sql, params); row=cur.fetchone(); "
        "print(json.dumps(list(row) if row else None)); conn.close()"
    )
    ok, output = _docker_exec_python(code)
    if not ok:
        return False, None, output
    try:
        return True, json.loads(output), ""
    except Exception as exc:
        return False, None, str(exc)


def _db_execute(sql: str, params: list[Any]) -> tuple[bool, str]:
    code = (
        "import sqlite3, json; "
        f"sql=json.loads({json.dumps(json.dumps(sql))}); "
        f"params=json.loads({json.dumps(json.dumps(params))}); "
        f"conn=sqlite3.connect('{DB_PATH}'); "
        "conn.execute(sql, params); conn.commit(); conn.close(); "
        "print(json.dumps({'ok': True}))"
    )
    ok, output = _docker_exec_python(code)
    if not ok:
        return False, output
    return True, output


def _update_pending_sql(request_id: str, user_id: str, sql_text: str) -> tuple[bool, str]:
    return _db_execute(
        "UPDATE pending_queries SET sql_text = ? WHERE request_id = ? AND user_id = ?",
        [sql_text, request_id, user_id],
    )


def _get_pending_status(request_id: str, user_id: str) -> str:
    ok, row, error = _db_fetchone(
        "SELECT status FROM pending_queries WHERE request_id = ? AND user_id = ?",
        [request_id, user_id],
    )
    if not ok or not row:
        return ""
    return row[0]


def _get_execution_result(request_id: str, user_id: str) -> dict | None:
    ok, row, _ = _db_fetchone(
        "SELECT result_json FROM execution_results WHERE request_id = ? AND user_id = ?",
        [request_id, user_id],
    )
    if not ok or not row:
        return None
    try:
        return json.loads(row[0])
    except Exception:
        return None


def check_double_approve(recorder: CheckRecorder, headers: dict, user_id: str):
    ask = _ask(
        headers,
        "Using public.order_items(product_id, net_amount), show top 5 product_id by total net_amount descending.",
    )
    request_id = ask.get("request_id")
    if not request_id:
        recorder.add("Double approve", "failed", "Missing request_id")
        return

    results: list[tuple[int, dict | str]] = []

    def run_execute():
        results.append(_execute(headers, request_id))

    t1 = threading.Thread(target=run_execute)
    t2 = threading.Thread(target=run_execute)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    status_codes = [item[0] for item in results]
    status = _get_pending_status(request_id, user_id)
    ok = status in {"executed", "failed", "running"} and 200 in status_codes
    detail = json.dumps({"status_codes": status_codes, "status": status}, ensure_ascii=False)
    recorder.add("Double approve", "passed" if ok else "failed", detail)


def check_error_masking(recorder: CheckRecorder, headers: dict, user_id: str):
    ask = _ask(
        headers,
        "Using public.order_items(product_id, net_amount), show top 5 product_id by total net_amount descending.",
    )
    request_id = ask.get("request_id")
    if not request_id:
        recorder.add("Raw error masking", "failed", "Missing request_id")
        return

    ok, error = _update_pending_sql(request_id, user_id, "SELECT * FROM not_a_table")
    if not ok:
        recorder.add("Raw error masking", "failed", f"Update pending failed: {error}")
        return
    status, payload = _execute(headers, request_id)
    if status != 200 or not isinstance(payload, dict):
        recorder.add("Raw error masking", "failed", f"Execute failed: {payload}")
        return

    error_text = payload.get("error", "") or ""
    ok = "not_a_table" not in error_text and "Query failed" in error_text
    recorder.add("Raw error masking", "passed" if ok else "failed", json.dumps(payload, ensure_ascii=False)[:900])

    status_value = _get_pending_status(request_id, user_id)
    recorder.add(
        "Failed status persisted",
        "passed" if status_value == "failed" else "failed",
        json.dumps({"status": status_value}, ensure_ascii=False),
    )


def check_storage_masking(recorder: CheckRecorder, headers: dict, user_id: str):
    ask = _ask(
        headers,
        "Using public.order_items(product_id, net_amount), show top 5 product_id by total net_amount descending.",
    )
    request_id = ask.get("request_id")
    if not request_id:
        recorder.add("Storage masking", "failed", "Missing request_id")
        return

    ok, error = _update_pending_sql(request_id, user_id, "SELECT 'test@example.com' AS email")
    if not ok:
        recorder.add("Storage masking", "failed", f"Update pending failed: {error}")
        return
    status, payload = _execute(headers, request_id)
    if status != 200 or not isinstance(payload, dict):
        recorder.add("Storage masking", "failed", f"Execute failed: {payload}")
        return

    result = _get_execution_result(request_id, user_id)
    data = (result or {}).get("data") or []
    masked = any("***" in str(value) for row in data for value in row.values())
    recorder.add(
        "Storage masking",
        "passed" if masked else "failed",
        json.dumps({"rows": data}, ensure_ascii=False)[:900],
    )


def run() -> CheckRecorder:
    recorder = CheckRecorder()

    admin = login(ADMIN_USER, ADMIN_PASS)
    user = login(APP_USER, APP_PASS)
    user_headers = _auth_headers(user["access_token"])

    check_double_approve(recorder, user_headers, user["user_id"])
    check_error_masking(recorder, user_headers, user["user_id"])
    check_storage_masking(recorder, user_headers, user["user_id"])

    recorder.add("Tool trace evidence", "skipped", "Requires internal trace capture")
    recorder.add("Recovery JSON truncation", "skipped", "Requires tool-call failure injection")
    recorder.add("MCP asyncio.run safety", "skipped", "Requires loop instrumentation")
    recorder.add("SQLite busy_timeout", "skipped", "Requires stress test")

    return recorder


def write_report(recorder: CheckRecorder):
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.now(timezone.utc).isoformat()
    lines = [
        "# Kur Logic Regression Internal",
        "",
        f"- Generated at (UTC): `{generated_at}`",
        f"- Base URL: `{BASE_URL}`",
        f"- Summary: `{recorder.passed}` passed / `{recorder.failed}` failed / `{recorder.skipped}` skipped",
        "",
        "## Results",
        "",
    ]
    for item in recorder.items:
        icon = {"passed": "✅", "failed": "❌", "skipped": "⚠️"}.get(item.status, "•")
        lines.append(f"- {icon} **{item.name}**: {item.detail}")
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    result = run()
    write_report(result)
    print(f"report={REPORT_PATH}")
    print(f"passed={result.passed} failed={result.failed} skipped={result.skipped}")
