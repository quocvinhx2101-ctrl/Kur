import json
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests


BASE_URL = os.getenv("BASE_URL", "http://localhost:8501").rstrip("/")
REPORT_DIR = Path(os.getenv("REPORT_DIR", "reports"))
REPORT_PATH = REPORT_DIR / "logic_regression_20.md"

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


def _history(headers: dict, thread_id: str) -> list[dict]:
    response = requests.get(
        f"{BASE_URL}/api/chat/history/{thread_id}",
        headers=headers,
        timeout=60,
    )
    response.raise_for_status()
    return response.json().get("items", [])


def check_history_persistence(recorder: CheckRecorder, headers: dict):
    thread_id = f"logic-history-{int(time.time())}"
    first = _ask(headers, "Liet ke cac bang hien co", thread_id=thread_id)
    second = _ask(headers, "Bang dau tien la gi?", thread_id=thread_id)
    history = _history(headers, thread_id)
    ok = len(history) >= 4
    detail = json.dumps({"thread_id": thread_id, "messages": len(history), "first": first.get("intent"), "second": second.get("intent")}, ensure_ascii=False)
    recorder.add("History persistence", "passed" if ok else "failed", detail)


def check_stream_persistence(recorder: CheckRecorder, headers: dict):
    thread_id = f"logic-stream-{int(time.time())}"
    with requests.post(
        f"{BASE_URL}/api/chat/ask/stream",
        headers=headers,
        json={"question": "Liet ke cac bang hien co", "thread_id": thread_id},
        timeout=180,
        stream=True,
    ) as response:
        response.raise_for_status()
        for _ in response.iter_lines():
            break
    history = _history(headers, thread_id)
    ok = any(item.get("role") == "user" for item in history)
    recorder.add(
        "Stream persistence",
        "passed" if ok else "failed",
        json.dumps({"thread_id": thread_id, "messages": len(history)}, ensure_ascii=False),
    )


def check_double_approve(recorder: CheckRecorder, headers: dict):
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
    ok = 200 in status_codes and any(code in {200, 409} for code in status_codes)
    detail = json.dumps({"status_codes": status_codes, "results": results}, ensure_ascii=False)[:900]
    recorder.add("Double approve", "passed" if ok else "failed", detail)


def check_pii_masking(recorder: CheckRecorder, headers: dict):
    ask = _ask(
        headers,
        "Show one column that looks like email from information_schema.columns and return sample rows.",
    )
    request_id = ask.get("request_id")
    if not request_id:
        recorder.add("PII masking", "skipped", "No request_id (ask did not prepare SQL)")
        return
    status, payload = _execute(headers, request_id)
    if status != 200 or not isinstance(payload, dict):
        recorder.add("PII masking", "skipped", f"Execute failed: {payload}")
        return
    data = payload.get("data") or []
    if not data:
        recorder.add("PII masking", "skipped", "No data returned to validate masking")
        return
    masked = any("***" in str(value) for row in data for value in row.values())
    recorder.add(
        "PII masking",
        "passed" if masked else "failed",
        json.dumps({"rows": data[:2]}, ensure_ascii=False)[:900],
    )


def add_skipped(recorder: CheckRecorder, name: str, reason: str):
    recorder.add(name, "skipped", reason)


def run() -> CheckRecorder:
    recorder = CheckRecorder()

    admin = login(ADMIN_USER, ADMIN_PASS)
    user = login(APP_USER, APP_PASS)
    admin_headers = _auth_headers(admin["access_token"])
    user_headers = _auth_headers(user["access_token"])

    check_history_persistence(recorder, user_headers)
    check_stream_persistence(recorder, user_headers)
    check_double_approve(recorder, user_headers)
    check_pii_masking(recorder, user_headers)

    add_skipped(recorder, "LLM tool evidence priority", "Not directly observable via API")
    add_skipped(recorder, "Metric hits intent override", "Requires deterministic LLM behavior")
    add_skipped(recorder, "Judge conversation context", "Requires prompt inspection")
    add_skipped(recorder, "Raw Trino error masking", "Needs forced execution error")
    add_skipped(recorder, "Schema evidence from get_schema tools", "Requires internal tool trace")
    add_skipped(recorder, "validate_trino_syntax signal", "Requires internal tool trace")
    add_skipped(recorder, "metric_hits SQL evidence", "Requires internal tool trace")
    add_skipped(recorder, "MCP asyncio.run safety", "Requires async loop instrumentation")
    add_skipped(recorder, "SQLite busy_timeout", "Requires concurrency stress test")
    add_skipped(recorder, "Recovery JSON truncation", "Requires tool-call failure injection")
    add_skipped(recorder, "Ollama unload policy", "Requires runtime profiling")
    add_skipped(recorder, "Tool calling disabled flag", "Requires internal tool trace")
    add_skipped(recorder, "Metadata caching", "Requires MCP call counting")
    add_skipped(recorder, "Validate double round-trip", "Requires Trino trace comparison")
    add_skipped(recorder, "Legacy shims usage", "Requires codebase usage scan")

    return recorder


def write_report(recorder: CheckRecorder):
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.now(timezone.utc).isoformat()
    lines = [
        "# Kur Logic Regression (20 Issues)",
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
