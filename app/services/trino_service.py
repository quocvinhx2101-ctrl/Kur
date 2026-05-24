import re
from typing import Any

import sqlglot
import trino
from sqlglot import exp

from app.core.config import load_settings
from app.services import metadata_service
from app.services.metadata_service import detect_sensitive_columns

BLOCKED_AST_TYPES = tuple(
    candidate
    for candidate in [
        getattr(exp, "Delete", None),
        getattr(exp, "Drop", None),
        getattr(exp, "Update", None),
        getattr(exp, "Insert", None),
        getattr(exp, "Alter", None),
        getattr(exp, "Create", None),
        getattr(exp, "Merge", None),
        getattr(exp, "Command", None),
    ]
    if candidate is not None
)


def _connect():
    settings = load_settings()
    return trino.dbapi.connect(
        host=settings.get("trino_host", "trino"),
        port=int(settings.get("trino_port", 8080)),
        user=settings.get("trino_user", "analyst"),
        catalog=settings.get("trino_catalog", "memory"),
        schema=settings.get("trino_schema", "default"),
        http_scheme=settings.get("trino_http_scheme", "http"),
        request_timeout=int(settings.get("query_timeout", 120)),
    )


def run_simple_query(sql: str, catalog: str | None = None, schema: str | None = None) -> list[list]:
    """Execute a lightweight metadata query (SHOW ... / information_schema) and return rows as lists."""
    settings = load_settings()
    conn = trino.dbapi.connect(
        host=settings.get("trino_host", "trino"),
        port=int(settings.get("trino_port", 8080)),
        user=settings.get("trino_user", "analyst"),
        catalog=catalog or settings.get("trino_catalog", "memory"),
        schema=schema or settings.get("trino_schema", "default"),
        http_scheme=settings.get("trino_http_scheme", "http"),
        request_timeout=10,
    )
    cur = conn.cursor()
    try:
        cur.execute(sql)
        return [list(row) for row in (cur.fetchall() or [])]
    finally:
        try:
            cur.close()
        except Exception:
            pass


def qualify_sql_with_metadata(sql_text: str) -> str:
    text = str(sql_text or "").strip()
    if not text:
        return text
    try:
        statements = sqlglot.parse(text, read="trino")
    except Exception:
        return text

    changed = False
    for statement in statements:
        for table_expr in statement.find_all(exp.Table):
            if not isinstance(table_expr, exp.Table):
                continue
            if table_expr.catalog and table_expr.db:
                continue
            table_name = str(table_expr.name or "").strip()
            if not table_name:
                continue
            resolved = metadata_service.resolve_table_name(table_name)
            if not resolved:
                continue
            parts = resolved.split(".")
            if len(parts) >= 3:
                table_expr.set("catalog", exp.Identifier(this=parts[-3]))
                table_expr.set("db", exp.Identifier(this=parts[-2]))
                table_expr.set("this", exp.Identifier(this=parts[-1]))
                changed = True
    if not changed:
        return text.rstrip("; \n\t")
    return "; ".join(statement.sql(dialect="trino") for statement in statements)


def inspect_sql_policy(sql_text: str) -> dict:
    text = str(sql_text or "").strip()
    if not text:
        return {"requires_elevated_approval": False, "warning": "", "sensitive_columns": []}

    column_names: list[str] = []
    wildcard_selected = False
    try:
        statements = sqlglot.parse(text, read="trino")
    except Exception:
        statements = []

    for statement in statements:
        for star_expr in statement.find_all(exp.Star):
            if isinstance(star_expr, exp.Star):
                wildcard_selected = True
        for col_expr in statement.find_all(exp.Column):
            if isinstance(col_expr, exp.Column):
                name = str(col_expr.name or "").strip()
                if name:
                    column_names.append(name)

    sensitive_columns = sorted(detect_sensitive_columns(column_names))
    warning_parts = []
    if sensitive_columns:
        warning_parts.append(
            "Query chạm vào cột nhạy cảm: " + ", ".join(sensitive_columns)
        )
    if wildcard_selected:
        warning_parts.append("Query dùng SELECT * nên có thể bao gồm cột nhạy cảm không mong muốn")

    requires_elevated_approval = bool(sensitive_columns or wildcard_selected)
    return {
        "requires_elevated_approval": requires_elevated_approval,
        "warning": ". ".join(warning_parts),
        "sensitive_columns": sensitive_columns,
    }


def validate_read_only_sql(sql_text: str) -> tuple[bool, str]:
    statements = []
    try:
        statements = [s for s in sqlglot.parse(sql_text, read="trino") if s is not None]
    except Exception as exc:
        return False, f"SQL parse error: {exc}"

    if not statements:
        return False, "SQL parse error: empty statement"
    if len(statements) != 1:
        return False, "Blocked SQL: only single-statement read-only queries are allowed."

    tree = statements[0]

    if isinstance(tree, BLOCKED_AST_TYPES):
        return False, "Blocked non-read-only SQL statement."

    sql_upper = sql_text.upper()
    _BLOCKED_TOKENS_SIMPLE = [
        "DROP ",
        "DELETE ",
        "UPDATE ",
        "INSERT ",
        "ALTER ",
        "TRUNCATE ",
        "MERGE ",
        "GRANT ",
        "REVOKE ",
        "START TRANSACTION",
        "CALL ",
        "SET SESSION",
        "RESET SESSION",
        "USE ",
    ]
    _BLOCKED_WORD_BOUNDARY = ["BEGIN", "COMMIT", "ROLLBACK"]
    if any(token in sql_upper for token in _BLOCKED_TOKENS_SIMPLE):
        return False, "Blocked potentially destructive SQL."
    if any(re.search(rf"\b{token}\b", sql_upper) for token in _BLOCKED_WORD_BOUNDARY):
        return False, "Blocked potentially destructive SQL."

    conn = _connect()
    cur = conn.cursor()
    try:
        explain_sql = sql_text.rstrip("; \n\t")
        cur.execute(f"EXPLAIN {explain_sql}")
        plan_rows = cur.fetchall()
        plan = "\n".join(str(row[0]) for row in plan_rows[:5]) if plan_rows else "EXPLAIN OK"
        return True, plan[:2000]
    except Exception as exc:
        return False, f"EXPLAIN failed: {exc}"
    finally:
        cur.close()
        conn.close()


def execute_sql(sql_text: str, assume_validated: bool = False) -> tuple[list[dict[str, Any]], list[str], str | None]:
    settings = load_settings()
    if not assume_validated:
        ok, summary = validate_read_only_sql(sql_text)
        if not ok:
            return [], [], summary
    retry_count = max(1, int(settings.get("query_retry", 1)))
    last_error = ""
    for _ in range(retry_count):
        conn = _connect()
        cur = conn.cursor()
        try:
            cur.execute(sql_text)
            rows = cur.fetchmany(int(settings.get("max_rows", 500)))
            columns = [desc[0] for desc in (cur.description or [])]
            data = [dict(zip(columns, row)) for row in rows]
            return data, columns, None
        except Exception as exc:
            last_error = str(exc)
        finally:
            cur.close()
            conn.close()
    return [], [], last_error or "Query execution failed"


def mask_rows_for_judge(rows: list[dict[str, Any]], columns: list[str]) -> list[dict[str, Any]]:
    sensitive = detect_sensitive_columns(columns)
    if not sensitive:
        return rows[:10]
    masked = []
    for row in rows[:10]:
        item = {}
        for key, value in row.items():
            item[key] = "***" if key in sensitive else value
        masked.append(item)
    return masked


def mask_rows_for_storage(rows: list[dict[str, Any]], columns: list[str]) -> list[dict[str, Any]]:
    sensitive = detect_sensitive_columns(columns)
    if not sensitive:
        return rows
    masked = []
    for row in rows:
        item = {}
        for key, value in row.items():
            item[key] = "***" if key in sensitive else value
        masked.append(item)
    return masked
