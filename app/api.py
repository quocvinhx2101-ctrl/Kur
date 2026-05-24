"""Kur API."""
import asyncio
import json
import os
import sqlite3
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

import requests
import trino
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from agent.graph import build_ask_graph, build_async_sqlite_checkpointer, build_execute_graph
from app.core import config as cfg
from app.models.api_models import AdminSettingsUpdate, AskRequest, ChatResponse, ExecuteRequest, HealthResponse, HistoryResponse, LoginRequest, LoginResponse
from app.services import llm_runtime, metadata_service, semantic_service, thread_service
from app.services.auth_service import authenticate_user, get_current_user, issue_token, require_admin
from app.services.gravitino_mcp_client import GravitinoMCPClient
from app.services.pending_query_store import get_execution_result, get_pending_request, mark_request_status
from app.services.sqlite_store import init_state_db


SETTINGS_ALLOWED_FIELDS: dict[str, type] = {
    "llm_mode": str,
    "unified_provider": str,
    "unified_model": str,
    "openai_api_key": str,
    "anthropic_api_key": str,
    "gemini_api_key": str,
    "groq_api_key": str,
    "ollama_url": str,
    "orchestrator_provider": str,
    "generator_provider": str,
    "judge_provider": str,
    "orchestrator_model": str,
    "generator_model": str,
    "judge_model": str,
    "trino_host": str,
    "trino_port": int,
    "trino_catalog": str,
    "trino_schema": str,
    "trino_user": str,
    "trino_http_scheme": str,
    "gravitino_url": str,
    "gravitino_mcp_url": str,
    "gravitino_ui_url": str,
    "phoenix_ui_url": str,
    "trino_ui_url": str,
    "query_timeout": int,
    "query_retry": int,
    "max_rows": int,
    "pending_ttl_seconds": int,
    "llm_timeout_seconds": int,
    "language": str,
}

PROVIDER_SETTING_FIELDS = {"orchestrator_provider", "generator_provider", "judge_provider"}
LLM_MODE_FIELDS = {"llm_mode"}
UNIFIED_PROVIDER_FIELDS = {"unified_provider"}


_API_KEY_FIELDS = {"openai_api_key", "anthropic_api_key", "gemini_api_key", "groq_api_key"}


def _validated_settings_payload(payload: dict[str, Any]) -> dict[str, Any]:
    validated: dict[str, Any] = {}
    for key, value in (payload or {}).items():
        if key not in SETTINGS_ALLOWED_FIELDS:
            raise HTTPException(status_code=400, detail=f"Unsupported settings key: {key}")
        expected_type = SETTINGS_ALLOWED_FIELDS[key]
        if expected_type is int:
            try:
                casted = int(value)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Invalid integer for {key}") from exc
            if casted <= 0:
                raise HTTPException(status_code=400, detail=f"{key} must be > 0")
            validated[key] = casted
            continue
        if value is None:
            continue
        text_value = str(value).strip()
        if key in _API_KEY_FIELDS and "\u2022" in text_value:
            continue
        if key in PROVIDER_SETTING_FIELDS and text_value not in cfg.NODE_PROVIDER_OPTIONS:
            raise HTTPException(status_code=400, detail=f"Invalid provider for {key}: {text_value}")
        if key in UNIFIED_PROVIDER_FIELDS and text_value not in cfg.NODE_PROVIDER_OPTIONS:
            raise HTTPException(status_code=400, detail=f"Invalid provider for {key}: {text_value}")
        if key in LLM_MODE_FIELDS and text_value not in cfg.LLM_MODE_OPTIONS:
            raise HTTPException(status_code=400, detail=f"Invalid llm_mode: {text_value}")
        validated[key] = text_value
    return validated


def _probe_trino(settings: dict) -> dict:
    host = settings.get("trino_host", "trino")
    port = int(settings.get("trino_port", 8080))
    catalog = settings.get("trino_catalog", "memory")
    schema = settings.get("trino_schema", "default")
    user = settings.get("trino_user", "analyst")
    scheme = settings.get("trino_http_scheme", "http")
    try:
        conn = trino.dbapi.connect(
            host=host,
            port=port,
            user=user,
            catalog=catalog,
            schema=schema,
            http_scheme=scheme,
            request_timeout=8,
        )
        cur = conn.cursor()
        cur.execute("SELECT 1")
        row = cur.fetchone()
        cur.close()
        conn.close()
        return {
            "status": "healthy",
            "host": host,
            "port": port,
            "catalog": catalog,
            "schema": schema,
            "user": user,
            "probe": row[0] if row else None,
        }
    except Exception as exc:
        return {
            "status": "degraded",
            "host": host,
            "port": port,
            "catalog": catalog,
            "schema": schema,
            "user": user,
            "error": str(exc),
        }


def _safe_identifier(value: str, fallback: str) -> str:
    candidate = str(value or "").strip()
    if not candidate:
        return fallback
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")
    return candidate if all(ch in allowed for ch in candidate) else fallback


def _probe_datasource_overview(settings: dict) -> dict:
    host = settings.get("trino_host", "trino")
    port = int(settings.get("trino_port", 8080))
    user = settings.get("trino_user", "analyst")
    scheme = settings.get("trino_http_scheme", "http")
    catalog = _safe_identifier(settings.get("trino_catalog", "memory"), "memory")
    schema = _safe_identifier(settings.get("trino_schema", "default"), "default")
    try:
        conn = trino.dbapi.connect(
            host=host,
            port=port,
            user=user,
            catalog=catalog,
            schema=schema,
            http_scheme=scheme,
            request_timeout=10,
        )
        cur = conn.cursor()
        cur.execute("SHOW CATALOGS")
        catalogs = [str(row[0]) for row in (cur.fetchall() or []) if row and row[0]]

        cur.execute(f"SHOW SCHEMAS FROM {catalog}")
        schemas = [str(row[0]) for row in (cur.fetchall() or []) if row and row[0]]

        tables: list[str] = []
        table_count = 0
        if schema in schemas:
            cur.execute(f"SHOW TABLES FROM {catalog}.{schema}")
            tables = [str(row[0]) for row in (cur.fetchall() or []) if row and row[0]]
            table_count = len(tables)

        cur.close()
        conn.close()
        return {
            "status": "healthy",
            "active_catalog": catalog,
            "active_schema": schema,
            "available_catalogs": catalogs,
            "available_schemas": schemas,
            "table_count": table_count,
            "sample_tables": tables[:12],
            "postgres_catalog_detected": "postgresql" in catalogs,
        }
    except Exception as exc:
        return {
            "status": "degraded",
            "active_catalog": catalog,
            "active_schema": schema,
            "available_catalogs": [],
            "available_schemas": [],
            "table_count": 0,
            "sample_tables": [],
            "postgres_catalog_detected": False,
            "error": str(exc),
        }


def _probe_ollama(settings: dict) -> dict:
    base_url = str(settings.get("ollama_url", "http://localhost:11434")).rstrip("/")
    try:
        resp = requests.get(f"{base_url}/api/tags", timeout=8)
        resp.raise_for_status()
        payload = resp.json()
        models = [item.get("name", "") for item in payload.get("models", []) if item.get("name")]
        return {"status": "healthy", "url": base_url, "models": models}
    except Exception as exc:
        return {"status": "degraded", "url": base_url, "error": str(exc), "models": []}


def _probe_gravitino_mcp(settings: dict) -> dict:
    mcp_url = settings.get("gravitino_mcp_url")
    mcp = GravitinoMCPClient(url=mcp_url)
    try:
        tools = mcp.list_tools()
        return {"status": "healthy", "url": mcp_url, "tools": tools}
    except Exception as exc:
        probe: dict[str, Any] = {}
        try:
            if mcp_url:
                resp = requests.get(str(mcp_url), timeout=5)
                probe = {"http_status": resp.status_code}
                if resp.status_code == 404:
                    probe["hint"] = "Configured MCP URL returns 404. Check GRAVITINO_MCP_URL or MCP server deployment."
        except Exception:
            pass
        return {"status": "degraded", "url": mcp_url, "error": str(exc), **probe}


def _probe_sqlite() -> dict:
    path = str(cfg.STATE_DB_PATH)
    try:
        with sqlite3.connect(cfg.STATE_DB_PATH, timeout=5) as conn:
            conn.execute("SELECT 1")
        return {"status": "healthy", "path": path}
    except Exception as exc:
        return {"status": "degraded", "path": path, "error": str(exc)}

try:
    from phoenix.otel import register
    from openinference.instrumentation.langchain import LangChainInstrumentor

    tracer_provider = register(endpoint=os.getenv("PHOENIX_COLLECTOR_ENDPOINT", "http://phoenix:6006/v1/traces"))
    LangChainInstrumentor().instrument(tracer_provider=tracer_provider)
except Exception:
    pass

load_dotenv()
cfg.apply_settings(cfg.load_settings())
init_state_db()
semantic_service.ensure_semantic_files()


@asynccontextmanager
async def lifespan(app: FastAPI):
    checkpointer_cm = build_async_sqlite_checkpointer()
    checkpointer = await checkpointer_cm.__aenter__()
    app.state.ask_graph = build_ask_graph(checkpointer)
    app.state.execute_graph = build_execute_graph(checkpointer)
    app.state.checkpointer = checkpointer
    app.state.checkpointer_cm = checkpointer_cm
    yield
    try:
        await checkpointer_cm.__aexit__(None, None, None)
    except Exception:
        pass


app = FastAPI(title="Kur API", version="3.1", description="Native LangGraph RBAC Text-to-SQL Platform", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _timestamp() -> str:
    return datetime.utcnow().isoformat()


def _stream_event(event: str, data: dict) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8")


def _graph_config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


def _extract_assistant_payload(result: dict) -> tuple[str, dict]:
    messages = result.get("messages", []) or []
    assistant_message = messages[-1] if messages else {"content": result.get("answer", ""), "metadata": {}}
    return assistant_message.get("content", result.get("answer", "")), assistant_message.get("metadata", {})


def _persist_chat_turn(thread_id: str, user_id: str, question: str, result: dict):
    thread_service.create_thread(thread_id, user_id, question)
    thread_service.save_message(thread_id, "user", question, metadata={}, user_id=user_id)
    answer, metadata = _extract_assistant_payload(result)
    thread_service.save_message(thread_id, "assistant", answer, metadata=metadata, user_id=user_id)


def _persist_assistant_turn(thread_id: str, user_id: str, answer: str, metadata: dict | None = None):
    thread_service.create_thread(thread_id, user_id, answer)
    thread_service.save_message(thread_id, "assistant", answer, metadata=metadata or {}, user_id=user_id)


def _persist_user_turn(thread_id: str, user_id: str, question: str):
    thread_service.create_thread(thread_id, user_id, question)
    thread_service.save_message(thread_id, "user", question, metadata={}, user_id=user_id)


def _extract_node_name(event: dict) -> str:
    return event.get("metadata", {}).get("langgraph_node") or event.get("name", "")


def _event_message(prefix: str, name: str) -> str:
    clean = (name or "unknown").strip()
    return f"{prefix}: {clean}"


async def _run_blocking(func, *args, **kwargs):
    return await asyncio.to_thread(func, *args, **kwargs)


@app.post("/api/auth/login", response_model=LoginResponse)
def login(payload: LoginRequest):
    user = authenticate_user(payload.username, payload.password)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token = issue_token(user)
    return LoginResponse(access_token=token, role=user["role"], user_id=user["username"], username=user["username"])


@app.get("/api/chat/history", response_model=HistoryResponse)
def chat_history(limit: int = 30, user: dict = Depends(get_current_user)):
    items = [
        {"thread_id": item["thread_id"], "title": item["title"], "updated_at": item["updated_at"]}
        for item in thread_service.list_threads(user["user_id"], limit=limit)
    ]
    return HistoryResponse(items=items)


@app.get("/api/chat/history/{thread_id}")
def chat_history_detail(thread_id: str, user: dict = Depends(get_current_user)):
    return {"items": thread_service.get_messages(thread_id, user["user_id"], limit=200)}


@app.post("/api/chat/ask", response_model=ChatResponse)
async def chat_ask(payload: AskRequest, request: Request, user: dict = Depends(get_current_user)):
    if not payload.question.strip():
        raise HTTPException(status_code=400, detail="Question cannot be empty")
    thread_id = payload.thread_id or str(uuid.uuid4())
    question_text = payload.question.strip()
    await _run_blocking(_persist_user_turn, thread_id, user["user_id"], question_text)
    start = time.time()
    try:
        result = await request.app.state.ask_graph.ainvoke(
            {
                "user_id": user["user_id"],
                "thread_id": thread_id,
                "question": question_text,
                "messages": [{"role": "user", "content": question_text, "metadata": {}}],
            },
            config=_graph_config(thread_id),
        )
    except Exception as exc:
        await _run_blocking(
            _persist_assistant_turn,
            thread_id,
            user["user_id"],
            "Yêu cầu gặp lỗi trong quá trình xử lý. Vui lòng thử lại.",
            {"error": str(exc)},
        )
        raise HTTPException(status_code=503, detail=f"Ask pipeline failed: {exc}") from exc
    answer, metadata = _extract_assistant_payload(result)
    await _run_blocking(thread_service.save_message, thread_id, "assistant", answer, metadata, user["user_id"])
    return ChatResponse(
        question=payload.question,
        thread_id=thread_id,
        answer=answer,
        sql=result.get("sql") or metadata.get("sql"),
        intent=result.get("intent"),
        error=result.get("error"),
        requires_approval=result.get("requires_approval", False),
        requires_elevated_approval=result.get("requires_elevated_approval", False) or metadata.get("requires_elevated_approval", False),
        policy_warning=result.get("policy_warning") or metadata.get("policy_warning"),
        sensitive_columns=result.get("sensitive_columns", []) or metadata.get("sensitive_columns", []),
        requires_clarification=result.get("requires_clarification", False),
        clarification_question=result.get("clarification_question"),
        request_id=result.get("request_id") or metadata.get("request_id"),
        latency_ms=int((time.time() - start) * 1000),
        timestamp=_timestamp(),
    )


@app.post("/api/chat/ask/stream")
async def chat_ask_stream(payload: AskRequest, request: Request, user: dict = Depends(get_current_user)):
    if not payload.question.strip():
        raise HTTPException(status_code=400, detail="Question cannot be empty")
    thread_id = payload.thread_id or str(uuid.uuid4())

    async def event_iter():
        final_result = None
        success_event_emitted = False
        question_text = payload.question.strip()
        await _run_blocking(_persist_user_turn, thread_id, user["user_id"], question_text)
        graph_input = {
            "user_id": user["user_id"],
            "thread_id": thread_id,
            "question": question_text,
            "messages": [{"role": "user", "content": question_text, "metadata": {}}],
        }
        try:
            async for event in request.app.state.ask_graph.astream_events(
                graph_input,
                config=_graph_config(thread_id),
                version="v2",
            ):
                event_type = event.get("event", "")
                event_name = event.get("name", "")
                node_name = _extract_node_name(event)
                if event_name == "LangGraph" and event_type == "on_chain_end":
                    final_result = event.get("data", {}).get("output", {})
                    continue

                if event_type == "on_tool_start":
                    yield _stream_event(
                        "tool_call",
                        {
                            "phase": "start",
                            "tool": event_name,
                            "input": event.get("data", {}).get("input"),
                            "thread_id": thread_id,
                            "message": _event_message("Tool start", event_name),
                        },
                    )
                    continue
                if event_type == "on_tool_end":
                    output = event.get("data", {}).get("output")
                    rendered_output = output if isinstance(output, (str, int, float, bool)) else str(output)
                    yield _stream_event(
                        "tool_call",
                        {
                            "phase": "end",
                            "tool": event_name,
                            "output": (rendered_output or "")[:1200],
                            "thread_id": thread_id,
                            "message": _event_message("Tool end", event_name),
                        },
                    )
                    continue
                if event_type == "on_chat_model_start":
                    yield _stream_event(
                        "llm",
                        {
                            "phase": "start",
                            "model": event_name,
                            "thread_id": thread_id,
                            "message": _event_message("LLM start", event_name),
                        },
                    )
                    continue
                if event_type == "on_chat_model_end":
                    yield _stream_event(
                        "llm",
                        {
                            "phase": "end",
                            "model": event_name,
                            "thread_id": thread_id,
                            "message": _event_message("LLM end", event_name),
                        },
                    )
                    continue

                if not node_name:
                    continue
                if event_type == "on_chain_start":
                    yield _stream_event(
                        "stage",
                        {
                            "phase": "start",
                            "node": node_name,
                            "thread_id": thread_id,
                            "message": _event_message("Node start", node_name),
                        },
                    )
                    continue
                if event_type != "on_chain_end":
                    continue

                node_state = event.get("data", {}).get("output", {}) or {}
                if not isinstance(node_state, dict):
                    continue
                yield _stream_event(
                    "stage",
                    {
                        "phase": "end",
                        "node": node_name,
                        "thread_id": thread_id,
                        "message": _event_message("Node end", node_name),
                    },
                )
                if node_state.get("requires_clarification"):
                    yield _stream_event(
                        "clarification",
                        {"thread_id": thread_id, "question": node_state.get("clarification_question")},
                    )
                    success_event_emitted = True
                elif node_state.get("requires_approval"):
                    yield _stream_event(
                        "prepared",
                        {
                            "thread_id": thread_id,
                            "answer": node_state.get("answer", ""),
                            "sql": node_state.get("sql"),
                            "request_id": node_state.get("request_id"),
                            "requires_approval": True,
                            "requires_elevated_approval": node_state.get("requires_elevated_approval", False),
                            "policy_warning": node_state.get("policy_warning", ""),
                            "sensitive_columns": node_state.get("sensitive_columns", []),
                        },
                    )
                    success_event_emitted = True
                elif node_state.get("answer"):
                    yield _stream_event("done", {"thread_id": thread_id, "answer": node_state.get("answer")})
                    success_event_emitted = True
        except Exception as exc:
            yield _stream_event("error", {"thread_id": thread_id, "message": str(exc)})
            if not final_result:
                await _run_blocking(
                    _persist_assistant_turn,
                    thread_id,
                    user["user_id"],
                    "Yeu cau gap loi trong qua trinh xu ly.",
                    {"error": str(exc)},
                )
                final_result = None
        if final_result:
            answer, metadata = _extract_assistant_payload(final_result)
            await _run_blocking(_persist_assistant_turn, thread_id, user["user_id"], answer, metadata)
            if final_result.get("error") and not success_event_emitted:
                yield _stream_event("error", {"thread_id": thread_id, "message": final_result.get("error")})

    return StreamingResponse(event_iter(), media_type="text/event-stream")


@app.post("/api/chat/execute", response_model=ChatResponse)
async def chat_execute(payload: ExecuteRequest, request: Request, user: dict = Depends(get_current_user)):
    start = time.time()
    pending = await _run_blocking(get_pending_request, payload.request_id, user["user_id"])
    if not pending:
        raise HTTPException(status_code=404, detail="Request ID not found or expired")
    if pending.get("status") in {"executed", "failed"}:
        cached = await _run_blocking(get_execution_result, payload.request_id, user["user_id"])
        if cached:
            return ChatResponse(
                thread_id=cached.get("thread_id") or pending.get("thread_id"),
                question=cached.get("question", ""),
                answer=cached.get("answer", ""),
                sql=cached.get("sql"),
                data=cached.get("data"),
                columns=cached.get("columns"),
                intent="sql_query",
                error=cached.get("error"),
                latency_ms=int((time.time() - start) * 1000),
                timestamp=_timestamp(),
            )
    if pending.get("status") != "pending":
        raise HTTPException(status_code=409, detail=f"Request is in status: {pending.get('status')}")

    timeout_seconds = int(cfg.load_settings().get("query_timeout", 120))
    try:
        result = await asyncio.wait_for(
            request.app.state.execute_graph.ainvoke(
                {"request_id": payload.request_id, "user_id": user["user_id"]},
                config=_graph_config(f"execute:{payload.request_id}"),
            ),
            timeout=timeout_seconds,
        )
    except TimeoutError as exc:
        await _run_blocking(mark_request_status, payload.request_id, user["user_id"], "failed")
        raise HTTPException(status_code=504, detail="Execute request timed out") from exc
    answer = result.get("answer", "")
    metadata = {"sql": result.get("sql"), "columns": result.get("columns", []), "data": result.get("data", [])[:100]}
    await _run_blocking(
        thread_service.save_message,
        result.get("thread_id", pending["thread_id"]),
        "assistant",
        answer,
        metadata,
        user["user_id"],
    )
    return ChatResponse(
        thread_id=result.get("thread_id"),
        question=result.get("question", ""),
        answer=answer,
        sql=result.get("sql"),
        data=result.get("data"),
        columns=result.get("columns"),
        intent="sql_query",
        error=result.get("error"),
        latency_ms=int((time.time() - start) * 1000),
        timestamp=_timestamp(),
    )


@app.post("/api/chat/execute/stream")
async def chat_execute_stream(payload: ExecuteRequest, request: Request, user: dict = Depends(get_current_user)):
    pending = await _run_blocking(get_pending_request, payload.request_id, user["user_id"])
    if not pending:
        raise HTTPException(status_code=404, detail="Request ID not found or expired")

    if pending.get("status") in {"executed", "failed"}:
        cached = await _run_blocking(get_execution_result, payload.request_id, user["user_id"])

        async def cached_event_iter():
            if cached:
                yield _stream_event("stage", {"phase": "end", "node": "resume", "request_id": payload.request_id, "message": "Resumed cached result"})
                if cached.get("answer"):
                    yield _stream_event("answer_chunk", {"chunk": cached.get("answer")})
                yield _stream_event("result", cached)
            else:
                yield _stream_event("error", {"request_id": payload.request_id, "message": "Result not available for resume"})

        return StreamingResponse(cached_event_iter(), media_type="text/event-stream")

    if pending.get("status") != "pending":
        raise HTTPException(status_code=409, detail=f"Request is in status: {pending.get('status')}")

    async def event_iter():
        queue: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=200)

        async def _producer():
            final_result = None
            try:
                async for event in request.app.state.execute_graph.astream_events(
                    {"request_id": payload.request_id, "user_id": user["user_id"]},
                    config=_graph_config(f"execute:{payload.request_id}"),
                    version="v2",
                ):
                    node_name = _extract_node_name(event)
                    if event.get("name") == "LangGraph" and event.get("event") == "on_chain_end":
                        final_result = event.get("data", {}).get("output", {})
                        continue
                    if not node_name:
                        continue
                    if event.get("event") == "on_chain_start":
                        await queue.put(
                            _stream_event(
                                "stage",
                                {
                                    "phase": "start",
                                    "node": node_name,
                                    "request_id": payload.request_id,
                                    "message": _event_message("Node start", node_name),
                                },
                            )
                        )
                        continue
                    if event.get("event") != "on_chain_end":
                        continue

                    node_state = event.get("data", {}).get("output", {}) or {}
                    if not isinstance(node_state, dict):
                        continue
                    await queue.put(
                        _stream_event(
                            "stage",
                            {
                                "phase": "end",
                                "node": node_name,
                                "request_id": payload.request_id,
                                "message": _event_message("Node end", node_name),
                            },
                        )
                    )
                    if node_name == "judge_node" and node_state.get("answer"):
                        await queue.put(_stream_event("answer_chunk", {"chunk": node_state.get("answer")}))
            except Exception as exc:
                await queue.put(_stream_event("error", {"request_id": payload.request_id, "message": str(exc)}))

            cached_result = await _run_blocking(get_execution_result, payload.request_id, user["user_id"])
            result_payload = final_result if isinstance(final_result, dict) and final_result else (cached_result or {})
            if result_payload:
                await _run_blocking(
                    thread_service.save_message,
                    result_payload.get("thread_id", pending["thread_id"]),
                    "assistant",
                    result_payload.get("answer", ""),
                    {
                        "sql": result_payload.get("sql"),
                        "columns": result_payload.get("columns", []),
                        "data": result_payload.get("data", [])[:100],
                    },
                    user["user_id"],
                )
                if result_payload.get("error"):
                    await queue.put(_stream_event("error", {"request_id": payload.request_id, "message": result_payload.get("error")}))
                await queue.put(_stream_event("result", result_payload))
            await queue.put(None)

        asyncio.create_task(_producer())

        while True:
            item = await queue.get()
            if item is None:
                break
            yield item

    return StreamingResponse(event_iter(), media_type="text/event-stream")


@app.post("/api/chat/pending/{request_id}/skip")
def skip_pending_request(request_id: str, user: dict = Depends(get_current_user)):
    payload = get_pending_request(request_id, user["user_id"])
    if not payload or payload.get("status") != "pending":
        raise HTTPException(status_code=404, detail="Request ID not found or expired")
    mark_request_status(request_id, user["user_id"], "skipped")
    return {"status": "ok", "request_id": request_id}


@app.get("/api/chat/pending/{request_id}")
def get_pending_status(request_id: str, user: dict = Depends(get_current_user)):
    payload = get_pending_request(request_id, user["user_id"])
    if not payload:
        raise HTTPException(status_code=404, detail="Request ID not found or expired")
    return {"status": payload.get("status", "")}


@app.get("/api/admin/health", response_model=HealthResponse)
def admin_health(admin: dict = Depends(require_admin)):
    settings = cfg.load_settings()
    services = {
        "trino": _probe_trino(settings),
        "gravitino_mcp": _probe_gravitino_mcp(settings),
        "ollama": _probe_ollama(settings),
        "sqlite": _probe_sqlite(),
        "llm_runtime": llm_runtime.runtime_provider_status(),
    }
    return HealthResponse(status="ok", services=services)


@app.get("/api/admin/settings")
def admin_get_settings(admin: dict = Depends(require_admin)):
    settings = cfg.load_settings()
    return {
        **settings,
        "openai_api_key": cfg.mask_key(settings.get("openai_api_key", "")),
        "anthropic_api_key": cfg.mask_key(settings.get("anthropic_api_key", "")),
        "gemini_api_key": cfg.mask_key(settings.get("gemini_api_key", "")),
        "groq_api_key": cfg.mask_key(settings.get("groq_api_key", "")),
    }


@app.post("/api/admin/settings")
def admin_save_settings(payload: AdminSettingsUpdate, admin: dict = Depends(require_admin)):
    current = cfg.load_settings()
    validated = _validated_settings_payload(payload.model_dump(exclude_none=True))
    for key, value in validated.items():
        current[key] = value
    cfg.save_settings(current)
    cfg.apply_settings(current)
    return {"status": "ok"}


@app.get("/api/admin/ollama/models")
def admin_ollama_models(admin: dict = Depends(require_admin)):
    return {"items": llm_runtime.list_ollama_models()}


@app.get("/api/admin/semantic/load")
def admin_load_semantic(admin: dict = Depends(require_admin)):
    return {"content": semantic_service.load_metrics_text()}


@app.post("/api/admin/semantic/save")
def admin_save_semantic(payload: dict, admin: dict = Depends(require_admin)):
    try:
        semantic_service.save_metrics(payload.get("content", ""))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid semantic YAML: {exc}") from exc
    return {"status": "ok"}


@app.post("/api/admin/semantic/reload")
def admin_reload_semantic(admin: dict = Depends(require_admin)):
    semantic_service.ensure_semantic_files()
    metadata_service.clear_metadata_cache()
    return {"status": "ok", "message": "Metadata reloaded"}


@app.get("/api/admin/external-links")
def admin_external_links(admin: dict = Depends(require_admin)):
    settings = cfg.load_settings()
    return {
        "items": [
            {"label": "LangGraph Traces", "url": settings.get("phoenix_ui_url", "http://localhost:6006")},
            {"label": "Gravitino Catalog", "url": settings.get("gravitino_ui_url", "http://localhost:8090")},
            {"label": "Trino UI", "url": settings.get("trino_ui_url", "http://localhost:8082")},
        ]
    }


@app.get("/api/admin/datasource/overview")
def admin_datasource_overview(admin: dict = Depends(require_admin)):
    settings = cfg.load_settings()
    return _probe_datasource_overview(settings)
