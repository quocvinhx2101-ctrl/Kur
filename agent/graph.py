"""Kur LangGraph orchestration."""
import json
import operator
import re
import uuid
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Annotated, AsyncIterator, Literal

import aiosqlite
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field
from typing_extensions import TypedDict

from app.core.config import STATE_DB_PATH, load_settings
from app.services import llm_runtime, metadata_service, pending_query_store, semantic_service, trino_service


class AskState(TypedDict, total=False):
    user_id: str
    thread_id: str
    question: str
    messages: Annotated[list[dict], operator.add]
    intent: str
    answer: str
    requires_clarification: bool
    clarification_question: str
    requires_approval: bool
    request_id: str
    sql: str
    schema_context: str
    metric_context: str
    validation_summary: str
    requires_elevated_approval: bool
    policy_warning: str
    sensitive_columns: list[str]
    error: str
    orchestrator_decision: dict
    tool_trace: list[dict]


class ExecuteState(TypedDict, total=False):
    user_id: str
    request_id: str
    thread_id: str
    question: str
    sql: str
    data: list[dict]
    columns: list[str]
    answer: str
    error: str


class SearchTablesInput(BaseModel):
    query: str = Field(description="Natural language query to discover relevant tables")


class GetSchemaInput(BaseModel):
    table_name: str = Field(description="Fully qualified table name")


class ListSchemasInput(BaseModel):
    catalog: str | None = Field(default=None, description="Optional catalog name")


class SearchMetricInput(BaseModel):
    query: str = Field(description="Business metric keyword")


class SearchColumnHintsInput(BaseModel):
    table_name: str = Field(description="Table name for metadata hints")
    column_names: list[str] = Field(default_factory=list, description="Optional subset of columns")


class ValidateTrinoSyntaxInput(BaseModel):
    sql_text: str = Field(description="Read-only SQL candidate for validation")


@tool("list_catalogs")
def list_catalogs_tool() -> dict:
    """List catalogs from Gravitino MCP metadata adapter."""
    return {"catalogs": metadata_service.list_catalogs()}


@tool("list_schemas", args_schema=ListSchemasInput)
def list_schemas_tool(catalog: str | None = None) -> dict:
    """List schemas from Gravitino MCP metadata adapter."""
    return {"schemas": metadata_service.list_schemas(catalog)}


@tool("search_tables", args_schema=SearchTablesInput)
def search_tables_tool(query: str) -> dict:
    """Search candidate tables from Gravitino MCP metadata adapter."""
    return {"tables": metadata_service.find_candidate_tables(query)[:8]}


@tool("list_tables")
def list_tables_tool() -> dict:
    """List table names from Gravitino MCP metadata adapter."""
    return {"tables": metadata_service.list_tables()}


@tool("get_schema", args_schema=GetSchemaInput)
def get_schema_tool(table_name: str) -> dict:
    """Fetch table schema from Gravitino MCP metadata adapter."""
    return metadata_service.get_table_schema(table_name)


@tool("get_table_schema", args_schema=GetSchemaInput)
def get_table_schema_tool(table_name: str) -> dict:
    """Fetch table schema from Gravitino MCP metadata adapter."""
    return metadata_service.get_table_schema(table_name)


@tool("search_business_metric", args_schema=SearchMetricInput)
def search_business_metric_tool(query: str) -> dict:
    """Lookup curated business metrics from semantic YAML."""
    return {"metrics": semantic_service.search_business_metric(query)}


@tool("search_column_hints", args_schema=SearchColumnHintsInput)
def search_column_hints_tool(table_name: str, column_names: list[str] | None = None) -> dict:
    """Lookup curated column hints from metadata adapter."""
    return metadata_service.search_column_hints(table_name, column_names=column_names or [])


@tool("validate_trino_syntax", args_schema=ValidateTrinoSyntaxInput)
def validate_trino_syntax_tool(sql_text: str) -> dict:
    """Validate read-only SQL candidate with Trino-safe checks."""
    ok, summary = trino_service.validate_read_only_sql(sql_text)
    return {"ok": ok, "summary": summary}


ORCHESTRATOR_TOOLS = [
    list_catalogs_tool,
    list_schemas_tool,
    list_tables_tool,
    search_tables_tool,
    get_table_schema_tool,
    get_schema_tool,
    search_business_metric_tool,
    search_column_hints_tool,
    validate_trino_syntax_tool,
]
ORCHESTRATOR_TOOL_MAP = {item.name: item for item in ORCHESTRATOR_TOOLS}


def _message(role: str, content: str, **metadata) -> dict:
    return {"role": role, "content": content, "metadata": metadata}


def _normalize_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        chunks = []
        for item in content:
            if isinstance(item, dict):
                chunks.append(str(item.get("text", "")))
            else:
                chunks.append(str(item))
        return "".join(chunks)
    return str(content or "")


def _state_to_lc_messages(messages: list[dict]) -> list:
    items = []
    for message in messages:
        role = message.get("role", "")
        content = message.get("content", "")
        if role == "assistant":
            items.append(AIMessage(content=content))
        elif role == "user":
            items.append(HumanMessage(content=content))
    return items


def _extract_sql_from_response(text: str) -> str:
    raw = (text or "").strip()
    match = re.search(r"```(?:sql|SQL|trino)?\s*\n?(.*?)```", raw, re.DOTALL)
    if match:
        return match.group(1).strip()
    return raw.removeprefix("```sql").removeprefix("```SQL").removeprefix("```").removesuffix("```").strip()


def _json_from_text(text: str) -> dict:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[-1]
    if raw.endswith("```"):
        raw = raw.rsplit("```", 1)[0]
    start = raw.find("{")
    end = raw.rfind("}")
    if start >= 0 and end > start:
        raw = raw[start : end + 1]
    return json.loads(raw)


def _normalize_orchestrator_decision(payload: dict) -> dict:
    intent = str(payload.get("intent") or "clarification").strip().lower()
    if intent not in {"meta_chat", "schema_lookup", "sql_query", "clarification"}:
        intent = "clarification"

    requires_clarification = bool(payload.get("requires_clarification", False))
    clarification_question = str(payload.get("clarification_question") or "").strip()
    assistant_response = str(payload.get("assistant_response") or "").strip()

    candidate_tables = payload.get("candidate_tables")
    if not isinstance(candidate_tables, list):
        candidate_tables = []
    normalized_tables = []
    for item in candidate_tables:
        if not isinstance(item, dict):
            continue
        table_name = str(item.get("table") or "").strip()
        columns = item.get("columns") if isinstance(item.get("columns"), list) else []
        normalized_columns = []
        for col in columns:
            if not isinstance(col, dict):
                continue
            normalized_columns.append(
                {
                    "name": str(col.get("name") or "").strip(),
                    "data_type": str(col.get("data_type") or "").strip(),
                }
            )
        if table_name:
            normalized_tables.append({"table": table_name, "columns": normalized_columns})

    metric_hits = payload.get("metric_hits")
    if not isinstance(metric_hits, list):
        metric_hits = []

    notes = str(payload.get("notes") or "").strip()
    normalized = {
        "intent": intent,
        "requires_clarification": requires_clarification,
        "clarification_question": clarification_question,
        "assistant_response": assistant_response,
        "candidate_tables": normalized_tables,
        "metric_hits": metric_hits,
        "notes": notes,
    }
    if payload.get("error"):
        normalized["error"] = str(payload.get("error"))
    if normalized["intent"] != "sql_query":
        normalized["requires_clarification"] = normalized["requires_clarification"] or normalized["intent"] == "clarification"
    return normalized


def _render_schema_context(candidates: list[dict]) -> str:
    lines = []
    for item in candidates[:6]:
        table = item.get("table") or item.get("name") or ""
        columns = item.get("columns", [])
        rendered = ", ".join(f"{col.get('name')} {col.get('data_type', '')}".strip() for col in columns[:30])
        lines.append(f"TABLE {table}: {rendered}")
    return "\n".join(lines)


def _render_conversation(messages: list[dict]) -> str:
    return "\n".join(f"{item.get('role')}: {item.get('content')}" for item in messages[-12:])


def _extract_candidates(decision: dict, tool_trace: list[dict]) -> list[dict]:
    tool_candidates: list[dict] = []
    for item in reversed(tool_trace):
        tool_name = item.get("tool")
        result = item.get("result") or {}
        if tool_name in {"get_schema", "get_table_schema"} and isinstance(result, dict):
            table_name = str(result.get("table") or "").strip()
            columns = result.get("columns") if isinstance(result.get("columns"), list) else []
            if table_name:
                tool_candidates.append({"table": table_name, "columns": columns})
        if tool_name == "search_tables" and isinstance(result, dict):
            tables = result.get("tables") if isinstance(result.get("tables"), list) else []
            for table in tables:
                if isinstance(table, dict):
                    tool_candidates.append(table)
                elif isinstance(table, str) and table.strip():
                    tool_candidates.append({"table": table.strip(), "columns": []})

    decision_candidates = decision.get("candidate_tables") or []
    merged = _merge_candidates(tool_candidates, decision_candidates, limit=8)
    return merged[:8]


def _normalize_metric_item(metric: dict) -> dict:
    if not isinstance(metric, dict):
        return {}
    return {
        "name": str(metric.get("name") or "").strip(),
        "description": str(metric.get("description") or "").strip(),
        "formula": str(metric.get("formula") or "").strip(),
        "dimensions": metric.get("dimensions") if isinstance(metric.get("dimensions"), list) else [],
        "synonyms": metric.get("synonyms") if isinstance(metric.get("synonyms"), list) else [],
        "grain": str(metric.get("grain") or "").strip(),
        "caveats": metric.get("caveats") if isinstance(metric.get("caveats"), list) else [],
    }


def _merge_metric_hits(primary: list[dict], secondary: list[dict], limit: int = 8) -> list[dict]:
    merged: list[dict] = []
    seen: set[str] = set()
    for item in [*(primary or []), *(secondary or [])]:
        normalized = _normalize_metric_item(item)
        name = normalized.get("name", "")
        if not name or name in seen:
            continue
        seen.add(name)
        merged.append(normalized)
        if len(merged) >= limit:
            break
    return merged


def _is_data_intent(intent: str) -> bool:
    return str(intent or "").strip().lower() in {"sql_query", "schema_lookup"}


def _get_composite_search_query(messages: list[dict], n: int = 3) -> str:
    questions = []
    for item in reversed(messages):
        if item.get("role") == "user" and len(questions) < n:
            questions.append(str(item.get("content") or ""))
    return " ".join(reversed(questions))


def _ensure_metric_hits(
    decision: dict,
    tool_trace: list[dict],
    question: str,
    config: dict | None = None,
    messages: list[dict] | None = None,
) -> tuple[dict, list[dict]]:
    intent = str(decision.get("intent") or "").strip().lower()
    if not _is_data_intent(intent):
        return decision, tool_trace
    composite_query = _get_composite_search_query(messages or [], n=3) if messages else question
    search_query = composite_query if composite_query.strip() else question
    try:
        metric_tool = ORCHESTRATOR_TOOL_MAP.get("search_business_metric")
        metric_result = metric_tool.invoke({"query": search_query}, config=config) if metric_tool else {"metrics": []}
        if not isinstance(metric_result, dict):
            metric_result = {"metrics": []}
    except Exception as exc:
        metric_result = {"metrics": [], "error": str(exc)}
    updated_trace = [*tool_trace, {"tool": "search_business_metric", "args": {"query": search_query}, "result": metric_result}]
    merged_hits = _merge_metric_hits(decision.get("metric_hits") or [], metric_result.get("metrics") or [])
    updated_decision = {**decision, "metric_hits": merged_hits}
    return updated_decision, updated_trace


def _render_hints_context(candidates: list[dict]) -> str:
    try:
        hints = semantic_service.load_metadata_hints()
    except Exception:
        return ""
    columns_hints = hints.get("columns") if isinstance(hints.get("columns"), list) else []
    if not columns_hints:
        return ""
    candidate_bare: set[str] = set()
    for item in candidates:
        table = str(item.get("table") or "").strip()
        if table:
            candidate_bare.add(table.lower())
            candidate_bare.add(table.lower().split(".")[-1])
    lines = []
    for hint in columns_hints:
        if not isinstance(hint, dict):
            continue
        hint_table = str(hint.get("table") or "").strip().lower()
        hint_bare = hint_table.split(".")[-1]
        if hint_table not in candidate_bare and hint_bare not in candidate_bare:
            continue
        col = str(hint.get("column") or "").strip()
        desc = str(hint.get("description") or "").strip()
        enum_values = hint.get("enum_values")
        if not col:
            continue
        parts = [f"table={hint.get('table')}, column={col}"]
        if desc:
            parts.append(f"description={desc}")
        if isinstance(enum_values, list) and enum_values:
            parts.append(f"allowed_values={enum_values}")
        lines.append(" | ".join(parts))
    return "\n".join(lines)


def _render_metric_context(metric_hits: list[dict]) -> str:
    metrics = _merge_metric_hits(metric_hits or [], [])
    if not metrics:
        return "[]"
    lines = ["Priority metric rules (use these formulas first when relevant):"]
    for metric in metrics[:6]:
        lines.append(f"- name: {metric.get('name', '')}")
        if metric.get("formula"):
            lines.append(f"  formula: {metric.get('formula')}")
        if metric.get("dimensions"):
            lines.append(f"  dimensions: {', '.join(str(item) for item in metric.get('dimensions', []))}")
        if metric.get("synonyms"):
            lines.append(f"  synonyms: {', '.join(str(item) for item in metric.get('synonyms', []))}")
        if metric.get("caveats"):
            lines.append(f"  caveats: {', '.join(str(item) for item in metric.get('caveats', []))}")
    lines.append("Raw metric JSON:")
    lines.append(json.dumps(metrics, ensure_ascii=False))
    return "\n".join(lines)


def _tool_result_has_signal(result: object) -> bool:
    if isinstance(result, dict):
        if result.get("error"):
            return False
        if "ok" in result:
            return bool(result.get("ok"))
        for key in ("tables", "columns", "metrics", "schemas", "catalogs"):
            value = result.get(key)
            if isinstance(value, list) and value:
                return True
            if isinstance(value, str) and value.strip():
                return True
            if isinstance(value, bool):
                return True
        summary = result.get("summary")
        if isinstance(summary, str) and summary.strip():
            return True
        return False
    if isinstance(result, list):
        return len(result) > 0
    return bool(result)


def _has_sql_evidence(decision: dict, tool_trace: list[dict]) -> bool:
    if decision.get("candidate_tables"):
        return True
    sql_tools = {"search_tables", "list_tables", "get_table_schema", "get_schema", "validate_trino_syntax"}
    for item in tool_trace:
        if item.get("tool") in sql_tools and _tool_result_has_signal(item.get("result")):
            return True
    return False


_ABSOLUTE_META_HINTS = ["bạn có nhớ", "tôi đã hỏi", "tôi vừa hỏi"]


def _looks_like_meta_chat(question: str) -> bool:
    lowered = str(question or "").strip().lower()
    if not lowered:
        return False
    return any(hint in lowered for hint in _ABSOLUTE_META_HINTS)


def _last_user_question(messages: list[dict]) -> str:
    for item in reversed(messages):
        if item.get("role") == "user":
            return str(item.get("content") or "")
    return ""


def _merge_candidates(primary: list[dict], secondary: list[dict], limit: int = 8) -> list[dict]:
    merged: list[dict] = []
    seen: set[str] = set()
    for item in [*(primary or []), *(secondary or [])]:
        if not isinstance(item, dict):
            continue
        table_name = str(item.get("table") or "").strip()
        if not table_name or table_name in seen:
            continue
        seen.add(table_name)
        merged.append(item)
        if len(merged) >= limit:
            break
    return merged


def _metadata_fallback_candidates(question: str) -> list[dict]:
    by_name = metadata_service.find_candidate_tables(question)[:8]
    by_column = metadata_service.find_candidate_tables_by_columns(question, limit=8)
    return _merge_candidates(by_name, by_column, limit=8)


def _recover_orchestrator_without_tools(
    messages: list[dict],
    model_name: str,
    fallback_candidates: list[dict],
    fallback_metrics: list[dict],
    original_error: str,
) -> dict:
    last_question = _last_user_question(messages)
    if _looks_like_meta_chat(last_question):
        return {
            "intent": "meta_chat",
            "requires_clarification": False,
            "clarification_question": "",
            "assistant_response": "Mình có thể trả lời câu hỏi meta trong phiên chat hiện tại mà không cần truy vấn SQL.",
            "candidate_tables": [],
            "metric_hits": [],
            "notes": "fallback_meta_without_tools",
            "error": original_error,
        }

    prompt_candidates = fallback_candidates[:8]
    prompt_metrics = fallback_metrics[:6]
    recovery_prompt = (
        "Bạn đang ở chế độ RECOVERY cho Orchestrator khi tool calling gặp lỗi. "
        "Không được gọi tool. Chỉ được dựa trên context và metadata đã cung cấp để trả về JSON hợp lệ.\n"
        "Schema bắt buộc:\n"
        "{"
        '"intent":"meta_chat|schema_lookup|sql_query|clarification",'
        '"requires_clarification":true|false,'
        '"clarification_question":"string",'
        '"assistant_response":"string",'
        '"candidate_tables":[{"table":"...","columns":[{"name":"...","data_type":"..."}]}],'
        '"metric_hits":[...],'
        '"notes":"string"'
        "}.\n"
        "Nếu có candidate_tables hoặc metric_hits thì ưu tiên intent=sql_query, requires_clarification=false.\n"
        f"Error: {original_error}\n"
        f"Conversation:\n{_render_conversation(messages)}\n"
        f"Known candidate tables:\n{json.dumps(prompt_candidates, ensure_ascii=False)}\n"
        f"Known metric hits:\n{json.dumps(prompt_metrics, ensure_ascii=False)}\n"
        "Trả về DUY NHẤT JSON."
    )
    recovered_text = llm_runtime.invoke_model(
        model_name,
        recovery_prompt,
        node_role="orchestrator",
    )
    try:
        recovered_payload = _json_from_text(_normalize_text(recovered_text))
        normalized = _normalize_orchestrator_decision(recovered_payload)
        normalized["error"] = original_error
        if not normalized.get("candidate_tables") and fallback_candidates:
            normalized["candidate_tables"] = fallback_candidates
        if not normalized.get("metric_hits") and fallback_metrics:
            normalized["metric_hits"] = fallback_metrics
        return normalized
    except Exception:
        if fallback_candidates or fallback_metrics:
            return {
                "intent": "sql_query",
                "requires_clarification": False,
                "clarification_question": "",
                "assistant_response": "",
                "candidate_tables": fallback_candidates,
                "metric_hits": fallback_metrics,
                "notes": "fallback_metadata_after_recovery_parse_error",
                "error": original_error,
            }
        return _fallback_orchestrator_decision(f"Orchestrator recovery failed: {original_error}")


def _fallback_orchestrator_decision(error_text: str) -> dict:
    clarification = (
        "Mình chưa phân tích được đầy đủ ngữ cảnh do lỗi orchestration. "
        "Bạn có thể diễn đạt rõ hơn mục tiêu dữ liệu và phạm vi thời gian được không?"
    )
    return {
        "intent": "clarification",
        "requires_clarification": True,
        "clarification_question": clarification,
        "assistant_response": clarification,
        "candidate_tables": [],
        "metric_hits": [],
        "error": error_text,
    }


def _extract_failed_generation_json(exc_str: str) -> dict | None:
    for pattern in [
        r"['\"]failed_generation['\"]\s*:\s*'((?:[^'\\]|\\.)+?)'(?=\s*[,}])",
        r"['\"]failed_generation['\"]\s*:\s*\"((?:[^\"\\]|\\.)+?)\"(?=\s*[,}])",
    ]:
        match = re.search(pattern, exc_str, re.DOTALL)
        if match:
            try:
                raw = match.group(1).replace("\\'", "'").replace('\\"', '"')
                wrapper = json.loads(raw)
                if isinstance(wrapper, dict) and "arguments" in wrapper:
                    return wrapper["arguments"]
                return wrapper if isinstance(wrapper, dict) else None
            except Exception:
                continue
    return None


def _estimate_convo_chars(convo: list) -> int:
    total = 0
    for msg in convo:
        content = getattr(msg, "content", "")
        total += len(str(content)) if content else 0
    return total


_CONVO_CHAR_BUDGET = 24000
_MAX_TOOL_ITERATIONS = 4
_TOOL_RESULT_CAP = 2000


def _run_orchestrator_agent(messages: list[dict], config: dict | None = None) -> tuple[dict, list[dict]]:
    settings = load_settings()
    model_name = settings.get("orchestrator_model", "qwen2.5:3b")
    resolved_model = llm_runtime.resolve_model_for_node(model_name, "orchestrator")
    llm_with_tools = llm_runtime.bind_tool_calling_model(model_name, ORCHESTRATOR_TOOLS, node_role="orchestrator")
    system_prompt = SystemMessage(
        content=(
            "Bạn là Orchestrator Agent cho Kur text-to-SQL platform. "
            "Bạn phải dùng tool khi cần metadata trước khi kết luận. "
            "Nếu người dùng đã nêu rõ bảng/cột hoặc cung cấp tên bảng đầy đủ (catalog.schema.table), "
            "hãy ưu tiên intent=sql_query và requires_clarification=false. "
            "Nếu câu hỏi yêu cầu CTE/window function hoặc ranking, vẫn xử lý như sql_query khi có đủ schema. "
            "Phân loại intent:\n"
            "- meta_chat: giải thích kết quả, tại sao ra số đó, nên dùng công thức/bên nào, so sánh 2 cách tính, "
            "phân tích sự khác biệt, câu hỏi về lịch sử hội thoại, trí nhớ phiên chat. "
            "→ Trả lời bằng assistant_response, KHÔNG chuẩn bị SQL, KHÔNG gọi tool metadata.\n"
            "- schema_lookup: catalog nào, schema nào, bảng nào tồn tại. → Gọi list_catalogs/list_schemas/list_tables.\n"
            "- sql_query: cần số liệu từ dữ liệu thực. → Tìm bảng, metric, gen SQL.\n"
            "- clarification: không rõ CẢ measure lẫn scope.\n"
            "Lưu ý: meta_chat là GIÁ TRỊ intent trong JSON, KHÔNG phải tên tool/function để gọi. "
            "Bạn BẮT BUỘC chỉ trả về DUY NHẤT một JSON object hợp lệ, không markdown, không code fence, không text thừa. "
            "JSON phải parse được bởi json.loads ngay lần đầu. "
            "Luôn dùng key chữ thường đúng chính tả, boolean phải là true/false chuẩn JSON. "
            "Luôn trả về đủ mọi key trong schema dưới đây, kể cả khi rỗng. "
            "Chỉ đặt requires_clarification=true khi KHÔNG RÕ CẢ HAI: (a) không biết tính gì, VÀ (b) không biết trên data nào. "
            "Nếu metric đã rõ (doanh thu, lợi nhuận...) và không có filter entity cụ thể → mặc định TẤT CẢ, không hỏi lại. "
            "Nếu metric_hits không rỗng → ưu tiên intent=sql_query, requires_clarification=false ngay.\n"
            "Schema bắt buộc:\n"
            "{"
            "\"intent\":\"meta_chat|schema_lookup|sql_query|clarification\","
            "\"requires_clarification\":true|false,"
            "\"clarification_question\":\"string\","
            "\"assistant_response\":\"string\","
            "\"candidate_tables\":[{\"table\":\"...\",\"columns\":[{\"name\":\"...\",\"data_type\":\"...\"}]}],"
            "\"metric_hits\":[...],"
            "\"notes\":\"string\""
            "}. "
            "Không bịa schema. Không thêm key ngoài schema trừ khi là key error khi có lỗi runtime."
        )
    )
    convo = [system_prompt, *_state_to_lc_messages(messages)]
    tool_trace: list[dict] = []
    tool_call_seen: dict[str, dict] = {}
    if getattr(llm_with_tools, "tool_calling_disabled", False):
        tool_trace.append(
            {
                "tool": "tool_calling_disabled",
                "result": {
                    "provider": getattr(llm_with_tools, "tool_calling_provider", ""),
                    "model": getattr(llm_with_tools, "tool_calling_model", ""),
                },
            }
        )

    try:
        for _iter in range(_MAX_TOOL_ITERATIONS):
            if _iter > 0 and _estimate_convo_chars(convo) > _CONVO_CHAR_BUDGET:
                break
            try:
                response = llm_with_tools.invoke(convo, config=config)
            except Exception as exc:
                original_error = f"Orchestrator tool-call failed: {exc}"
                failed_gen = _extract_failed_generation_json(str(exc))
                if failed_gen:
                    try:
                        normalized = _normalize_orchestrator_decision(failed_gen)
                        normalized["error"] = original_error
                        enriched_decision, enriched_trace = _ensure_metric_hits(
                            normalized,
                            tool_trace,
                            _last_user_question(messages),
                            config=config,
                            messages=messages,
                        )
                        return enriched_decision, enriched_trace
                    except Exception:
                        pass
                fallback_question = _last_user_question(messages)
                fallback_candidates = _metadata_fallback_candidates(fallback_question)
                fallback_metrics = semantic_service.search_business_metric(fallback_question)
                recovered = _recover_orchestrator_without_tools(
                    messages=messages,
                    model_name=resolved_model,
                    fallback_candidates=fallback_candidates,
                    fallback_metrics=fallback_metrics,
                    original_error=original_error,
                )
                enriched_decision, enriched_trace = _ensure_metric_hits(
                    recovered,
                    tool_trace,
                    fallback_question,
                    config=config,
                    messages=messages,
                )
                return enriched_decision, enriched_trace
            convo.append(response)
            tool_calls = getattr(response, "tool_calls", []) or []
            if not tool_calls:
                try:
                    parsed = _json_from_text(_normalize_text(response.content))
                    normalized = _normalize_orchestrator_decision(parsed)
                    enriched_decision, enriched_trace = _ensure_metric_hits(
                        normalized,
                        tool_trace,
                        _last_user_question(messages),
                        config=config,
                        messages=messages,
                    )
                    return enriched_decision, enriched_trace
                except Exception as exc:
                    fallback_question = _last_user_question(messages)
                    fallback_candidates = _metadata_fallback_candidates(fallback_question)
                    fallback_metrics = semantic_service.search_business_metric(fallback_question)
                    recovered = _recover_orchestrator_without_tools(
                        messages=messages,
                        model_name=resolved_model,
                        fallback_candidates=fallback_candidates,
                        fallback_metrics=fallback_metrics,
                        original_error=f"Invalid orchestrator JSON: {exc}",
                    )
                    enriched_decision, enriched_trace = _ensure_metric_hits(
                        recovered,
                        tool_trace,
                        fallback_question,
                        config=config,
                        messages=messages,
                    )
                    return enriched_decision, enriched_trace

            for call in tool_calls:
                tool_name = call.get("name", "")
                args = call.get("args") or {}
                dedup_key = f"{tool_name}:{json.dumps(args, sort_keys=True, default=str)}"
                if dedup_key in tool_call_seen:
                    result = tool_call_seen[dedup_key]
                else:
                    current_tool = ORCHESTRATOR_TOOL_MAP.get(tool_name)
                    if not current_tool:
                        result = {"error": f"Unknown tool: {tool_name}"}
                    else:
                        try:
                            result = current_tool.invoke(args, config=config)
                        except Exception as exc:
                            result = {"error": str(exc)}
                    tool_call_seen[dedup_key] = result
                tool_trace.append({"tool": tool_name, "args": args, "result": result})
                convo.append(
                    ToolMessage(
                        content=json.dumps(result, ensure_ascii=False)[:_TOOL_RESULT_CAP],
                        tool_call_id=call.get("id", ""),
                    )
                )
    finally:
        llm_runtime.unload_if_ollama(resolved_model, node_role="orchestrator")

    fallback_decision = _fallback_orchestrator_decision("Tool-calling loop exceeded step limit")
    enriched_decision, enriched_trace = _ensure_metric_hits(
        fallback_decision,
        tool_trace,
        _last_user_question(messages),
        config=config,
        messages=messages,
    )
    return enriched_decision, enriched_trace


def _generate_sql_with_retry(question: str, messages: list[dict], schema_context: str, metric_context: str, hints_context: str = "") -> tuple[str, str]:
    settings = load_settings()
    prompt = llm_runtime.generate_sql_prompt(
        question=question,
        schema_context=schema_context,
        metric_context=metric_context,
        conversation_context=_render_conversation(messages),
        hints_context=hints_context,
    )
    sql_text = llm_runtime.invoke_model(
        settings.get("generator_model", "qwen2.5-coder:7b"),
        prompt,
        node_role="generator",
    ).strip()
    sql_text = _extract_sql_from_response(sql_text)
    sql_text = trino_service.qualify_sql_with_metadata(sql_text)
    ok, summary = trino_service.validate_read_only_sql(sql_text)
    if ok:
        return sql_text, summary
    retry_prompt = f"{prompt}\nPrevious SQL:\n{sql_text}\nValidation error:\n{summary}\nReturn corrected SQL only."
    retried = llm_runtime.invoke_model(
        settings.get("generator_model", "qwen2.5-coder:7b"),
        retry_prompt,
        node_role="generator",
    ).strip()
    retried = _extract_sql_from_response(retried)
    retried = trino_service.qualify_sql_with_metadata(retried)
    ok, summary = trino_service.validate_read_only_sql(retried)
    return (retried, summary) if ok else ("", summary)


def orchestrator_node(state: AskState, config: dict | None = None) -> AskState:
    question = state.get("question", "")
    if _looks_like_meta_chat(question):
        return {
            "intent": "meta_chat",
            "requires_clarification": False,
            "clarification_question": "",
            "orchestrator_decision": {"intent": "meta_chat", "requires_clarification": False,
                                      "clarification_question": "", "assistant_response": "",
                                      "candidate_tables": [], "metric_hits": [], "notes": "pre-check"},
            "tool_trace": [],
            "error": "",
        }
    decision, tool_trace = _run_orchestrator_agent(state.get("messages", []), config=config)
    intent = str(decision.get("intent") or "clarification")
    requires_clarification = bool(decision.get("requires_clarification", False))
    clarification_question = str(decision.get("clarification_question") or "").strip()
    assistant_response = str(decision.get("assistant_response") or "").strip()
    if requires_clarification and not clarification_question:
        clarification_question = "Bạn có thể cung cấp thêm ngữ cảnh để mình truy vấn chính xác hơn không?"

    candidates = _extract_candidates(decision, tool_trace)
    sql_evidence = _has_sql_evidence(decision, tool_trace)
    if intent == "sql_query" and not requires_clarification and not sql_evidence:
        fallback_candidates = _metadata_fallback_candidates(question)
        if fallback_candidates:
            candidates = _merge_candidates(fallback_candidates, candidates, limit=8)
            sql_evidence = True
    if intent == "sql_query" and not requires_clarification and not sql_evidence:
        if _looks_like_meta_chat(question):
            return {
                "intent": "meta_chat",
                "requires_clarification": False,
                "clarification_question": "",
                "orchestrator_decision": decision,
                "tool_trace": tool_trace,
                "error": decision.get("error", ""),
            }
        clarification = (
            "Mình chưa có đủ bằng chứng metadata để tạo SQL an toàn cho yêu cầu này. "
            "Bạn có thể xác nhận bảng/cột hoặc phạm vi dữ liệu cần dùng không?"
        )
        return {
            "intent": "clarification",
            "requires_clarification": True,
            "clarification_question": clarification,
            "answer": clarification,
            "orchestrator_decision": decision,
            "tool_trace": tool_trace,
            "messages": [_message("assistant", clarification, intent="clarification", clarification=True)],
            "error": decision.get("error", ""),
        }

    if intent == "meta_chat":
        return {
            "intent": "meta_chat",
            "requires_clarification": False,
            "clarification_question": "",
            "orchestrator_decision": decision,
            "tool_trace": tool_trace,
            "error": decision.get("error", ""),
        }

    if intent != "sql_query" or requires_clarification:
        content = clarification_question if requires_clarification else (assistant_response or "Mình đã ghi nhận yêu cầu.")
        return {
            "intent": intent,
            "requires_clarification": requires_clarification,
            "clarification_question": clarification_question,
            "answer": content,
            "orchestrator_decision": decision,
            "tool_trace": tool_trace,
            "messages": [_message("assistant", content, intent=intent, clarification=requires_clarification)],
            "error": decision.get("error", ""),
        }

    metric_hits = decision.get("metric_hits") or []
    for item in reversed(tool_trace):
        if item.get("tool") == "search_business_metric":
            metric_hits = _merge_metric_hits(metric_hits, (item.get("result") or {}).get("metrics", []))
            break

    return {
        "intent": "sql_query",
        "requires_clarification": False,
        "clarification_question": "",
        "schema_context": _render_schema_context(candidates),
        "metric_context": _render_metric_context(metric_hits),
        "orchestrator_decision": decision,
        "tool_trace": tool_trace,
    }


def meta_chat_node(state: AskState, config: dict | None = None) -> AskState:
    messages = state.get("messages", [])
    lc_msgs = _state_to_lc_messages(messages)
    system = SystemMessage(
        content=(
            "Bạn là assistant đang trò chuyện với user. "
            "Dựa vào lịch sử hội thoại phía trên, hãy trả lời câu hỏi của user "
            "một cách chính xác, ngắn gọn. "
            "Nếu user hỏi về câu hỏi trước đó, hãy tìm và trích dẫn nội dung thực tế từ lịch sử. "
            "Không bịa thông tin ngoài lịch sử hội thoại."
        )
    )
    try:
        llm = llm_runtime.get_simple_llm("orchestrator")
        answer = llm.invoke([system, *lc_msgs]).content
        answer = _normalize_text(answer).strip() or "Mình không tìm thấy thông tin phù hợp trong lịch sử hội thoại."
    except Exception as exc:
        answer = f"Mình gặp lỗi khi tra cứu lịch sử hội thoại: {exc}"
    return {
        "intent": "meta_chat",
        "requires_clarification": False,
        "clarification_question": "",
        "answer": answer,
        "messages": [_message("assistant", answer, intent="meta_chat", clarification=False)],
    }


def route_after_orchestrator(state: AskState) -> Literal["generator_node", "meta_chat_node", "__end__"]:
    intent = state.get("intent")
    if intent == "sql_query" and not state.get("requires_clarification"):
        return "generator_node"
    if intent == "meta_chat":
        return "meta_chat_node"
    return "__end__"


def generator_node(state: AskState) -> AskState:
    orchestrator_decision = state.get("orchestrator_decision") or {}
    candidates = _extract_candidates(orchestrator_decision, state.get("tool_trace") or [])
    hints_context = _render_hints_context(candidates)
    sql_text, validation_summary = _generate_sql_with_retry(
        question=state.get("question", ""),
        messages=state.get("messages", []),
        schema_context=state.get("schema_context", ""),
        metric_context=state.get("metric_context", ""),
        hints_context=hints_context,
    )
    if not sql_text:
        summary_text = str(validation_summary or "")
        summary_lower = summary_text.lower()
        if "table_not_found" in summary_lower or ("table" in summary_lower and "not found" in summary_lower):
            user_msg = (
                "Mình không tìm thấy bảng phù hợp trong schema. "
                "Bạn có thể chỉ rõ tên bảng cần dùng không?"
            )
            return {
                "error": validation_summary,
                "answer": user_msg,
                "requires_clarification": True,
                "clarification_question": user_msg,
                "messages": [_message("assistant", user_msg, clarification=True)],
            }
        if "column_not_found" in summary_lower or ("column" in summary_lower and "not found" in summary_lower):
            user_msg = (
                "Mình không tìm thấy cột phù hợp trong schema hiện tại. "
                "Bạn có thể xác nhận tên cột hoặc bảng cần dùng không?"
            )
            return {
                "error": validation_summary,
                "answer": user_msg,
                "requires_clarification": True,
                "clarification_question": user_msg,
                "messages": [_message("assistant", user_msg, clarification=True)],
            }
        user_msg = "Mình chưa thể tạo SQL hợp lệ cho yêu cầu này. Bạn có thể diễn đạt lại hoặc chỉ rõ bảng/cột cần dùng không?"
        return {"error": validation_summary, "answer": user_msg, "messages": [_message("assistant", user_msg)]}

    normalized_sql = sql_text.upper()
    blocked_profiling_tokens = [
        "APPROX_DISTINCT",
        "HISTOGRAM",
        "APPROX_PERCENTILE",
        "WIDTH_BUCKET(",
        "TABLESAMPLE",
    ]
    if any(token in normalized_sql for token in blocked_profiling_tokens):
        answer = "Mình không thể chuẩn bị truy vấn profiling trong /ask. Bạn có thể yêu cầu KPI/business metric cụ thể hơn."
        return {
            "error": "Blocked profiling SQL in ask path",
            "requires_clarification": True,
            "clarification_question": answer,
            "answer": answer,
            "messages": [_message("assistant", answer, clarification=True)],
        }

    request_id = str(uuid.uuid4())
    sql_policy = trino_service.inspect_sql_policy(sql_text)
    sensitive_columns = sql_policy.get("sensitive_columns", [])
    policy_warning = sql_policy.get("warning", "")
    requires_elevated_approval = bool(sql_policy.get("requires_elevated_approval", False))
    pending_query_store.create_pending_request(
        request_id=request_id,
        user_id=state.get("user_id", ""),
        thread_id=state.get("thread_id", ""),
        question=state.get("question", ""),
        sql_text=sql_text,
        validation_summary=validation_summary,
    )
    neutral = "Mình đã chuẩn bị SQL để lấy kết quả chính xác từ dữ liệu. Bấm Approve để chạy query."
    return {
        "sql": sql_text,
        "validation_summary": validation_summary,
        "request_id": request_id,
        "requires_approval": True,
        "requires_elevated_approval": requires_elevated_approval,
        "policy_warning": policy_warning,
        "sensitive_columns": sensitive_columns,
        "answer": neutral,
        "messages": [
            _message(
                "assistant",
                neutral,
                sql=sql_text,
                request_id=request_id,
                requires_elevated_approval=requires_elevated_approval,
                policy_warning=policy_warning,
                sensitive_columns=sensitive_columns,
            )
        ],
    }


def execute_query_node(state: ExecuteState) -> ExecuteState:
    payload = pending_query_store.get_pending_request(state.get("request_id", ""), state.get("user_id", ""))
    if not payload or payload.get("status") != "pending":
        return {"error": "Request ID not found or expired"}
    updated = pending_query_store.mark_request_status_if_current(
        state.get("request_id", ""),
        state.get("user_id", ""),
        "pending",
        "running",
    )
    if not updated:
        return {"error": "Request is already in progress or expired"}
    try:
        rows, columns, error = trino_service.execute_sql(payload["sql_text"], assume_validated=True)
    except Exception as exc:
        error = str(exc)
        rows, columns = [], []
    masked_rows = trino_service.mask_rows_for_storage(rows, columns)
    next_state: ExecuteState = {
        "request_id": state.get("request_id", ""),
        "user_id": state.get("user_id", ""),
        "thread_id": payload["thread_id"],
        "question": payload["question"],
        "sql": payload["sql_text"],
        "data": masked_rows,
        "columns": columns,
        "error": "",
    }
    if error:
        next_state["error"] = f"SQL execution failed: {error}"
        next_state["answer"] = "Query thực thi thất bại. Bạn có thể thử diễn đạt lại câu hỏi hoặc kiểm tra lại schema."
        pending_query_store.mark_request_status(state.get("request_id", ""), state.get("user_id", ""), "failed")
    pending_query_store.save_execution_result(
        request_id=state.get("request_id", ""),
        user_id=state.get("user_id", ""),
        thread_id=payload["thread_id"],
        result=next_state,
    )
    return next_state


def route_after_execute(state: ExecuteState) -> Literal["judge_node", "__end__"]:
    if state.get("error"):
        return "__end__"
    return "judge_node"


def judge_node(state: ExecuteState) -> ExecuteState:
    settings = load_settings()
    masked_rows = trino_service.mask_rows_for_judge(state.get("data", []), state.get("columns", []))
    prompt = llm_runtime.summarize_result_prompt(
        state.get("question", ""),
        state.get("sql", ""),
        state.get("columns", []),
        masked_rows,
    )
    answer = llm_runtime.invoke_model(settings.get("judge_model", "qwen2.5:1.5b"), prompt, node_role="judge")
    if not answer:
        answer = "Query executed successfully. No additional summary available."
    grounded_answer = answer
    pending_query_store.mark_request_status(state.get("request_id", ""), state.get("user_id", ""), "executed")
    pending_query_store.save_execution_result(
        request_id=state.get("request_id", ""),
        user_id=state.get("user_id", ""),
        thread_id=state.get("thread_id", ""),
        result={
            "request_id": state.get("request_id", ""),
            "user_id": state.get("user_id", ""),
            "thread_id": state.get("thread_id", ""),
            "question": state.get("question", ""),
            "sql": state.get("sql", ""),
            "data": state.get("data", []),
            "columns": state.get("columns", []),
            "answer": grounded_answer,
            "error": "",
        },
    )
    return {"answer": grounded_answer}


def build_ask_graph(checkpointer: AsyncSqliteSaver):
    graph = StateGraph(AskState)
    graph.add_node("orchestrator_node", orchestrator_node)
    graph.add_node("generator_node", generator_node)
    graph.add_node("meta_chat_node", meta_chat_node)
    graph.add_edge(START, "orchestrator_node")
    graph.add_conditional_edges("orchestrator_node", route_after_orchestrator)
    graph.add_edge("generator_node", END)
    graph.add_edge("meta_chat_node", END)
    return graph.compile(checkpointer=checkpointer)


def build_execute_graph(checkpointer: AsyncSqliteSaver):
    graph = StateGraph(ExecuteState)
    graph.add_node("execute_query_node", execute_query_node)
    graph.add_node("judge_node", judge_node)
    graph.add_edge(START, "execute_query_node")
    graph.add_conditional_edges("execute_query_node", route_after_execute)
    graph.add_edge("judge_node", END)
    return graph.compile(checkpointer=checkpointer)


@asynccontextmanager
async def build_async_sqlite_checkpointer() -> AsyncIterator[AsyncSqliteSaver]:
    async with aiosqlite.connect(str(STATE_DB_PATH)) as conn:
        await conn.execute("PRAGMA journal_mode=WAL;")
        await conn.execute("PRAGMA synchronous=NORMAL;")
        await conn.execute("PRAGMA busy_timeout=5000;")
        yield AsyncSqliteSaver(conn)
