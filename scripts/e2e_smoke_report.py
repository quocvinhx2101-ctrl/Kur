import json
import os
from datetime import datetime, timezone
from pathlib import Path

import requests


BASE_URL = os.getenv("BASE_URL", "http://localhost:8501").rstrip("/")
REPORT_DIR = Path(os.getenv("REPORT_DIR", "reports"))
REPORT_PATH = REPORT_DIR / "e2e_smoke_report.md"

ADMIN_USER = os.getenv("ADMIN_USER", "admin")
ADMIN_PASS = os.getenv("ADMIN_PASS", "admin123")
APP_USER = os.getenv("APP_USER", "user")
APP_PASS = os.getenv("APP_PASS", "user123")


class CheckRecorder:
    def __init__(self):
        self.items = []

    def add(self, name: str, passed: bool, detail: str):
        self.items.append({"name": name, "passed": passed, "detail": detail})

    @property
    def passed(self) -> int:
        return sum(1 for item in self.items if item["passed"])

    @property
    def failed(self) -> int:
        return sum(1 for item in self.items if not item["passed"])


def login(username: str, password: str) -> dict:
    response = requests.post(
        f"{BASE_URL}/api/auth/login",
        json={"username": username, "password": password},
        timeout=30,
    )
    response.raise_for_status()
    return response.json()


def run() -> CheckRecorder:
    checks = CheckRecorder()

    try:
        admin = login(ADMIN_USER, ADMIN_PASS)
        checks.add("Admin login", True, f"role={admin.get('role')}")
    except Exception as exc:
        checks.add("Admin login", False, str(exc))
        return checks

    try:
        user = login(APP_USER, APP_PASS)
        checks.add("User login", True, f"role={user.get('role')}")
    except Exception as exc:
        checks.add("User login", False, str(exc))
        return checks

    admin_headers = {"Authorization": f"Bearer {admin['access_token']}"}
    user_headers = {"Authorization": f"Bearer {user['access_token']}"}

    try:
        health = requests.get(f"{BASE_URL}/api/admin/health", headers=admin_headers, timeout=60).json()
        services = health.get("services", {})
        trino_ok = services.get("trino", {}).get("status") == "healthy"
        mcp_ok = services.get("gravitino_mcp", {}).get("status") == "healthy"
        checks.add("Admin health: Trino", trino_ok, json.dumps(services.get("trino", {}), ensure_ascii=False))
        checks.add("Admin health: MCP", mcp_ok, json.dumps(services.get("gravitino_mcp", {}), ensure_ascii=False)[:500])
    except Exception as exc:
        checks.add("Admin health", False, str(exc))

    try:
        ds = requests.get(f"{BASE_URL}/api/admin/datasource/overview", headers=admin_headers, timeout=30).json()
        ok = ds.get("status") == "healthy" and int(ds.get("table_count", 0)) > 0
        checks.add("Datasource overview", ok, json.dumps(ds, ensure_ascii=False)[:500])
    except Exception as exc:
        checks.add("Datasource overview", False, str(exc))

    try:
        ask = requests.post(
            f"{BASE_URL}/api/chat/ask",
            headers={**user_headers, "Content-Type": "application/json"},
            json={
                "question": "Using public.order_items(product_id, net_amount), show top 5 product_id by total net_amount descending.",
                "thread_id": None,
            },
            timeout=240,
        )
        if ask.status_code != 200:
            checks.add("Ask flow", False, ask.text[:500])
            return checks
        ask_payload = ask.json()
        requires_approval = bool(ask_payload.get("requires_approval"))
        request_id = ask_payload.get("request_id")
        checks.add("Ask flow", requires_approval and bool(request_id), json.dumps(ask_payload, ensure_ascii=False)[:600])

        if requires_approval and request_id:
            execute = requests.post(
                f"{BASE_URL}/api/chat/execute",
                headers={**user_headers, "Content-Type": "application/json"},
                json={"request_id": request_id},
                timeout=240,
            )
            if execute.status_code != 200:
                checks.add("Execute flow", False, execute.text[:500])
            else:
                payload = execute.json()
                ok = payload.get("status", "ok") != "error" and payload.get("thread_id")
                checks.add("Execute flow", bool(ok), json.dumps(payload, ensure_ascii=False)[:800])
    except Exception as exc:
        checks.add("Ask/Execute flow", False, str(exc))

    return checks


def write_report(checks: CheckRecorder):
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.now(timezone.utc).isoformat()
    lines = [
        "# Kur E2E Smoke Report",
        "",
        f"- Generated at (UTC): `{generated_at}`",
        f"- Base URL: `{BASE_URL}`",
        f"- Summary: `{checks.passed}` passed / `{checks.failed}` failed",
        "",
        "## Results",
        "",
    ]
    for item in checks.items:
        icon = "✅" if item["passed"] else "❌"
        lines.append(f"- {icon} **{item['name']}**: {item['detail']}")
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    result = run()
    write_report(result)
    print(f"report={REPORT_PATH}")
    print(f"passed={result.passed} failed={result.failed}")
