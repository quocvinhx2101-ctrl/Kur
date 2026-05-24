import json
import logging
import re
import time
import unicodedata

from app.services.gravitino_mcp_client import GravitinoMCPClient


SENSITIVE_COLUMN_KEYWORDS = {"email", "phone", "password", "hash", "card", "token", "secret", "ssn"}

logger = logging.getLogger(__name__)

_TABLE_INDEX_CACHE: list[dict] | None = None
_TABLE_INDEX_CACHE_AT: float = 0.0
_TABLE_INDEX_TTL: float = 120.0

_SCHEMA_CACHE: dict[str, tuple[dict, float]] = {}
_SCHEMA_CACHE_TTL: float = 120.0


def _get_client() -> GravitinoMCPClient:
    return GravitinoMCPClient()


def _trino_query(sql: str, catalog: str | None = None, schema: str | None = None) -> list[list]:
    try:
        from app.services.trino_service import run_simple_query  # lazy to avoid circular import
        return run_simple_query(sql, catalog=catalog, schema=schema)
    except Exception as exc:
        logger.warning("trino_fallback_failed sql=%r error=%s", sql[:80], exc)
        return []


def _trino_fallback_catalogs() -> list[str]:
    rows = _trino_query("SHOW CATALOGS")
    return [row[0] for row in rows if row and row[0]]


def _trino_fallback_schemas(catalog: str) -> list[str]:
    rows = _trino_query(f"SHOW SCHEMAS IN \"{catalog}\"")
    return [row[0] for row in rows if row and row[0]]


def _trino_fallback_tables(catalog: str, schema: str) -> list[str]:
    rows = _trino_query(f"SHOW TABLES IN \"{catalog}\".\"{schema}\"")
    return [f"{catalog}.{schema}.{row[0]}" for row in rows if row and row[0]]


def _trino_fallback_columns(catalog: str, schema: str, table: str) -> list[dict]:
    sql = (
        f"SELECT column_name, data_type, is_nullable "
        f"FROM \"{catalog}\".information_schema.columns "
        f"WHERE table_schema = '{schema}' AND table_name = '{table}'"
    )
    rows = _trino_query(sql)
    return [
        {"name": row[0], "type": row[1], "nullable": row[2] == "YES"}
        for row in rows if row and row[0]
    ]


def _tool_or_empty(name: str, arguments: dict | None = None) -> dict:
    try:
        result = _get_client().call_tool(name, arguments or {})
        if isinstance(result, dict):
            return result
        return {"value": result}
    except Exception as exc:
        logger.warning("mcp_tool_failed tool=%s error=%s", name, exc)
        return {"error": f"MCP tool {name} failed: {exc}", "items": []}


def _items_from_result(result: dict, keys: list[str]) -> list:
    for key in keys:
        value = result.get(key)
        if isinstance(value, list):
            return value
    value = result.get("value")
    if isinstance(value, list):
        return value
    result_text = result.get("result")
    if isinstance(result_text, str) and result_text.strip():
        try:
            parsed = json.loads(result_text)
            if isinstance(parsed, list):
                return parsed
            if isinstance(parsed, dict):
                for key in keys:
                    if isinstance(parsed.get(key), list):
                        return parsed.get(key)
                if isinstance(parsed.get("items"), list):
                    return parsed.get("items")
        except Exception:
            pass
    return result.get("items") if isinstance(result.get("items"), list) else []


def _normalize_name(item: object, keys: list[str]) -> str | None:
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        for key in keys:
            value = item.get(key)
            if value:
                return str(value)
    return None


def _normalize_token(value: str) -> str:
    lowered = str(value or "").lower()
    folded = unicodedata.normalize("NFKD", lowered).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9_]+", " ", folded).strip()


def _table_parts(table_name: str) -> tuple[str, str, str]:
    parts = [part for part in str(table_name or "").split(".") if part]
    if len(parts) >= 3:
        return parts[-3], parts[-2], parts[-1]
    if len(parts) == 2:
        return "", parts[0], parts[1]
    if len(parts) == 1:
        return "", "", parts[0]
    return "", "", ""


def _table_index() -> list[dict]:
    global _TABLE_INDEX_CACHE, _TABLE_INDEX_CACHE_AT
    now = time.monotonic()
    if _TABLE_INDEX_CACHE is not None and (now - _TABLE_INDEX_CACHE_AT) < _TABLE_INDEX_TTL:
        return _TABLE_INDEX_CACHE
    items = []
    for full_name in list_tables():
        catalog, schema, table = _table_parts(full_name)
        items.append(
            {
                "full_name": full_name,
                "catalog": catalog,
                "schema": schema,
                "table": table,
                "tokens": [token for token in _normalize_token(table).split() if token],
            }
        )
    _TABLE_INDEX_CACHE = items
    _TABLE_INDEX_CACHE_AT = now
    return items


def _first_successful_tool_call(calls: list[tuple[str, dict]]) -> dict:
    for name, arguments in calls:
        result = _tool_or_empty(name, arguments)
        if not result.get("error"):
            return result
    return {"items": []}


def _is_excluded_dict(obj: dict) -> bool:
    return str(obj.get("visibility", "visible")).lower() == "excluded"


def _strip_excluded(obj):
    if isinstance(obj, dict) and _is_excluded_dict(obj):
        return None
    if isinstance(obj, list):
        cleaned = []
        for item in obj:
            if isinstance(item, dict) and _is_excluded_dict(item):
                continue
            normalized = _strip_excluded(item)
            if normalized is not None:
                cleaned.append(normalized)
        return cleaned
    if isinstance(obj, dict):
        cleaned = {}
        for key, value in obj.items():
            normalized = _strip_excluded(value)
            if normalized is not None:
                cleaned[key] = normalized
        return cleaned
    return obj


_SKIP_CATALOGS = {"system", "jmx", "tpcds", "tpch", "memory"}


def list_tables() -> list[str]:
    catalogs = [c for c in list_catalogs() if c not in _SKIP_CATALOGS]
    discovered: list[str] = []
    for catalog in catalogs:
        for schema in list_schemas(catalog):
            result = _first_successful_tool_call(
                [
                    ("get_list_of_tables", {"catalog_name": catalog, "schema_name": schema}),
                    ("list_tables", {"catalog": catalog, "schema": schema}),
                    ("list_tables", {}),
                ]
            )
            items = _items_from_result(result, ["tables"])
            found_via_mcp = False
            for item in items:
                name = _normalize_name(item, ["fullName", "full_name", "name", "table"])
                if not name:
                    continue
                if "." not in name:
                    name = f"{catalog}.{schema}.{name}"
                discovered.append(name)
                found_via_mcp = True
            if not found_via_mcp and catalog not in _SKIP_CATALOGS and schema not in ("information_schema", "pg_catalog"):
                logger.info("list_tables: MCP empty for %s.%s, falling back to Trino", catalog, schema)
                discovered.extend(_trino_fallback_tables(catalog, schema))
    if discovered:
        return sorted(set(discovered))
    result = _first_successful_tool_call([("list_tables", {}), ("get_list_of_tables", {})])
    items = _items_from_result(result, ["tables"])
    normalized = []
    for item in items:
        name = _normalize_name(item, ["fullName", "full_name", "name", "table"])
        if name:
            normalized.append(name)
    return normalized


def list_catalogs() -> list[str]:
    result = _first_successful_tool_call([("get_list_of_catalogs", {}), ("list_catalogs", {})])
    items = _items_from_result(result, ["catalogs"])
    normalized = []
    for item in items:
        name = _normalize_name(item, ["fullName", "name", "catalog"])
        if name:
            normalized.append(name)
    if normalized:
        return normalized
    logger.info("list_catalogs: MCP empty, falling back to Trino SHOW CATALOGS")
    return _trino_fallback_catalogs()


def list_schemas(catalog: str | None = None) -> list[str]:
    calls = []
    if catalog:
        calls.append(("get_list_of_schemas", {"catalog_name": catalog}))
        calls.append(("list_schemas", {"catalog": catalog}))
    else:
        calls.append(("list_schemas", {}))
    result = _first_successful_tool_call(calls)
    items = _items_from_result(result, ["schemas"])
    normalized = []
    for item in items:
        name = _normalize_name(item, ["fullName", "name", "schema"])
        if name:
            normalized.append(name)
    if normalized:
        return normalized
    if catalog:
        logger.info("list_schemas: MCP empty, falling back to Trino SHOW SCHEMAS IN %s", catalog)
        return _trino_fallback_schemas(catalog)
    return normalized


def get_table_schema(table_name: str) -> dict:
    resolved_name = resolve_table_name(table_name) or table_name
    if not resolved_name:
        return {"table": table_name, "columns": []}
    return _cached_table_schema(resolved_name)


def _cached_table_schema(resolved_name: str) -> dict:
    now = time.monotonic()
    cached_entry = _SCHEMA_CACHE.get(resolved_name)
    if cached_entry is not None:
        cached_result, cached_at = cached_entry
        if (now - cached_at) < _SCHEMA_CACHE_TTL and cached_result.get("columns"):
            return cached_result
    parts = (resolved_name or "").split(".")
    calls = []
    if len(parts) >= 3:
        catalog_name = parts[-3]
        schema_name = parts[-2]
        bare_table_name = parts[-1]
        calls.append(
            (
                "get_table_metadata_details",
                {
                    "catalog_name": catalog_name,
                    "schema_name": schema_name,
                    "table_name": bare_table_name,
                },
            )
        )
    calls.append(("get_table_schema", {"table_name": resolved_name}))
    result = _first_successful_tool_call(calls)
    columns = _strip_excluded(result.get("columns", [])) or []
    visible = [column for column in columns if isinstance(column, dict)]
    if not visible and len(parts) >= 3:
        logger.info("_cached_table_schema: MCP empty for %s, falling back to Trino information_schema", resolved_name)
        visible = _trino_fallback_columns(parts[-3], parts[-2], parts[-1])
    schema = {"table": result.get("table") or resolved_name, "columns": visible}
    if visible:
        _SCHEMA_CACHE[resolved_name] = (schema, now)
    return schema


def search_column_hints(table_name: str, column_names: list[str] | None = None) -> dict:
    result = _tool_or_empty("search_column_hints", {"table_name": table_name, "column_names": column_names or []})
    payload = result if isinstance(result, dict) else {"value": result}
    return _strip_excluded(payload)


def find_candidate_tables(question: str) -> list[dict]:
    q = _normalize_token(question)
    q_tokens = [token for token in q.split() if token]
    q_token_set = set(q_tokens)
    results = []
    for item in _table_index():
        table_name = item["full_name"]
        short_name = item["table"].lower()
        table_tokens = set(item["tokens"])
        score = 0
        if short_name in q:
            score += 4
        overlap = q_token_set.intersection(table_tokens)
        score += len(overlap)
        if q_tokens and short_name.startswith(q_tokens[0]):
            score += 1
        if score > 0:
            schema = get_table_schema(table_name)
            results.append({"table": table_name, "score": score, "columns": schema.get("columns", [])})
    return sorted(results, key=lambda item: item["score"], reverse=True)


def find_candidate_tables_by_columns(question: str, limit: int = 8) -> list[dict]:
    q = _normalize_token(question)
    q_tokens = {token for token in q.split() if token}
    if not q_tokens:
        return []

    ranked = []
    for table_name in list_tables():
        schema = get_table_schema(table_name)
        columns = schema.get("columns", [])
        score = 0
        for column in columns:
            if not isinstance(column, dict):
                continue
            column_name = str(column.get("name") or "").strip()
            if not column_name:
                continue
            normalized_col = _normalize_token(column_name)
            col_tokens = {token for token in normalized_col.split() if token}
            if normalized_col in q_tokens:
                score += 4
            overlap = q_tokens.intersection(col_tokens)
            if overlap:
                score += len(overlap) * 2
            if any(token in normalized_col for token in q_tokens):
                score += 1
        if score > 0:
            ranked.append({"table": table_name, "score": score, "columns": columns})

    ranked.sort(key=lambda item: item["score"], reverse=True)
    return ranked[:max(1, int(limit))]


def resolve_table_name(table_name: str) -> str | None:
    candidate = str(table_name or "").strip()
    if not candidate:
        return None
    if candidate.count(".") >= 2:
        return candidate

    normalized = candidate.lower()
    exact_matches = []
    fuzzy_matches = []
    for item in _table_index():
        full_name = item["full_name"]
        short_name = item["table"].lower()
        if normalized == full_name.lower() or normalized == short_name:
            exact_matches.append(full_name)
            continue
        if normalized in short_name or short_name in normalized:
            fuzzy_matches.append(full_name)

    if len(exact_matches) == 1:
        return exact_matches[0]
    if len(exact_matches) > 1:
        return sorted(exact_matches)[0]
    if len(fuzzy_matches) == 1:
        return fuzzy_matches[0]
    if len(fuzzy_matches) > 1:
        return sorted(fuzzy_matches)[0]
    return None


def clear_metadata_cache():
    global _TABLE_INDEX_CACHE, _TABLE_INDEX_CACHE_AT
    _SCHEMA_CACHE.clear()
    _TABLE_INDEX_CACHE = None
    _TABLE_INDEX_CACHE_AT = 0.0


def detect_sensitive_columns(columns: list[str]) -> set[str]:
    detected = set()
    for column in columns:
        lower = str(column).lower()
        if any(keyword in lower for keyword in SENSITIVE_COLUMN_KEYWORDS):
            detected.add(column)
    return detected
