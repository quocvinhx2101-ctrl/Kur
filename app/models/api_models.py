from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: Literal["ADMIN", "USER"]
    user_id: str
    username: str


class AskRequest(BaseModel):
    question: str
    thread_id: Optional[str] = None


class ExecuteRequest(BaseModel):
    request_id: str


class ChatResponse(BaseModel):
    answer: str = ""
    thread_id: Optional[str] = None
    question: str = ""
    sql: Optional[str] = None
    data: Optional[list[dict[str, Any]]] = None
    columns: Optional[list[str]] = None
    intent: Optional[str] = None
    latency_ms: int = 0
    error: Optional[str] = None
    requires_approval: bool = False
    requires_elevated_approval: bool = False
    policy_warning: Optional[str] = None
    sensitive_columns: list[str] = Field(default_factory=list)
    requires_clarification: bool = False
    request_id: Optional[str] = None
    clarification_question: Optional[str] = None
    status: str = "ok"
    timestamp: str = ""


class ThreadSummary(BaseModel):
    thread_id: str
    title: str
    updated_at: str


class HistoryResponse(BaseModel):
    items: list[ThreadSummary] = Field(default_factory=list)


class HealthResponse(BaseModel):
    status: str
    services: dict[str, Any]


class AdminSettingsUpdate(BaseModel):
    llm_mode: Optional[Literal["unified", "advanced"]] = None
    unified_provider: Optional[Literal["ollama", "openai", "anthropic", "gemini", "groq"]] = None
    unified_model: Optional[str] = None
    openai_api_key: Optional[str] = None
    anthropic_api_key: Optional[str] = None
    gemini_api_key: Optional[str] = None
    groq_api_key: Optional[str] = None
    ollama_url: Optional[str] = None
    orchestrator_provider: Optional[Literal["ollama", "openai", "anthropic", "gemini", "groq"]] = None
    orchestrator_model: Optional[str] = None
    generator_provider: Optional[Literal["ollama", "openai", "anthropic", "gemini", "groq"]] = None
    generator_model: Optional[str] = None
    judge_provider: Optional[Literal["ollama", "openai", "anthropic", "gemini", "groq"]] = None
    judge_model: Optional[str] = None
    trino_host: Optional[str] = None
    trino_port: Optional[int] = None
    trino_catalog: Optional[str] = None
    trino_schema: Optional[str] = None
    trino_user: Optional[str] = None
    trino_http_scheme: Optional[str] = None
    gravitino_url: Optional[str] = None
    gravitino_mcp_url: Optional[str] = None
    gravitino_ui_url: Optional[str] = None
    phoenix_ui_url: Optional[str] = None
    trino_ui_url: Optional[str] = None
    query_timeout: Optional[int] = None
    query_retry: Optional[int] = None
    max_rows: Optional[int] = None
    pending_ttl_seconds: Optional[int] = None
    llm_timeout_seconds: Optional[int] = None
    language: Optional[str] = None
