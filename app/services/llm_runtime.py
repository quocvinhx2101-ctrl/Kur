import json
import logging
import os
import time
from typing import Callable

import requests
from langchain_community.chat_models import ChatOllama
from langchain_core.messages import HumanMessage

try:
    from langchain_anthropic import ChatAnthropic
except Exception:  # pragma: no cover
    ChatAnthropic = None

try:
    from langchain_openai import ChatOpenAI
except Exception:  # pragma: no cover
    ChatOpenAI = None

try:
    from langchain_google_genai import ChatGoogleGenerativeAI
except Exception:  # pragma: no cover
    ChatGoogleGenerativeAI = None

try:
    from langchain_groq import ChatGroq
except Exception:  # pragma: no cover
    ChatGroq = None

from app.core.config import NODE_PROVIDER_OPTIONS, load_settings

logger = logging.getLogger(__name__)


def list_ollama_models() -> list[str]:
    settings = load_settings()
    try:
        res = requests.get(f"{settings.get('ollama_url', 'http://localhost:11434')}/api/tags", timeout=10)
        res.raise_for_status()
        payload = res.json()
        return [item.get("name", "") for item in payload.get("models", []) if item.get("name")]
    except Exception:
        return []


def _provider_for_node(settings: dict, node_role: str) -> str:
    llm_mode = str(settings.get("llm_mode", "advanced") or "advanced").strip().lower()
    if llm_mode == "unified":
        provider = str(settings.get("unified_provider", "ollama") or "ollama").strip().lower()
        return provider if provider in NODE_PROVIDER_OPTIONS else "ollama"
    key = f"{(node_role or 'generator').strip().lower()}_provider"
    provider = str(settings.get(key, "ollama") or "ollama").strip().lower()
    return provider if provider in NODE_PROVIDER_OPTIONS else "ollama"


def _node_model_key(node_role: str) -> str:
    mapping = {
        "orchestrator": "orchestrator_model",
        "generator": "generator_model",
        "judge": "judge_model",
    }
    return mapping.get((node_role or "").strip().lower(), "generator_model")


def resolve_model_for_node(requested_model: str | None, node_role: str) -> str:
    return _resolve_model(load_settings(), requested_model, node_role)


def get_simple_llm(node_role: str = "orchestrator"):
    """Return a plain LLM (no tools bound) for free-form nodes such as meta_chat_node."""
    settings = load_settings()
    model = _resolve_model(settings, settings.get(_node_model_key(node_role)), node_role)
    return _build_chat_model(model, node_role)


def _resolve_model(settings: dict, requested_model: str | None, node_role: str) -> str:
    llm_mode = str(settings.get("llm_mode", "advanced") or "advanced").strip().lower()
    if llm_mode == "unified":
        unified_model = str(settings.get("unified_model", "") or "").strip()
        if unified_model:
            return unified_model
    model_from_settings = str(settings.get(_node_model_key(node_role), "") or "").strip()
    if model_from_settings:
        return model_from_settings
    if requested_model:
        return str(requested_model)
    return str(settings.get(_node_model_key(node_role), "qwen2.5:3b"))


def _coerce_response_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        chunks = []
        for item in content:
            if isinstance(item, dict):
                chunks.append(str(item.get("text", "")))
            else:
                text_attr = getattr(item, "text", None)
                chunks.append(str(text_attr if text_attr is not None else item))
        return "".join(chunks)
    return str(content or "")


def _build_chat_model(resolved_model: str, node_role: str):
    settings = load_settings()
    provider = _provider_for_node(settings, node_role)
    timeout_seconds = int(settings.get("llm_timeout_seconds", 90))
    if provider == "openai":
        if ChatOpenAI is None:
            raise RuntimeError("OpenAI provider selected but langchain-openai is not installed")
        kwargs = {
            "model": resolved_model,
            "temperature": 0,
            "timeout": timeout_seconds,
        }
        base_url = str(os.getenv("OPENAI_BASE_URL", "") or "").strip()
        if base_url:
            kwargs["base_url"] = base_url
        api_key = str(settings.get("openai_api_key", "") or os.getenv("OPENAI_API_KEY", "")).strip()
        if api_key:
            kwargs["api_key"] = api_key
        return ChatOpenAI(**kwargs)
    if provider == "anthropic":
        if ChatAnthropic is None:
            raise RuntimeError("Anthropic provider selected but langchain-anthropic is not installed")
        base_url = str(os.getenv("ANTHROPIC_BASE_URL", "") or "").strip()
        if base_url:
            os.environ["ANTHROPIC_BASE_URL"] = base_url
        kwargs = {
            "model": resolved_model,
            "temperature": 0,
            "timeout": timeout_seconds,
        }
        api_key = str(settings.get("anthropic_api_key", "") or os.getenv("ANTHROPIC_API_KEY", "")).strip()
        if api_key:
            kwargs["anthropic_api_key"] = api_key
        return ChatAnthropic(**kwargs)
    if provider == "gemini":
        if ChatGoogleGenerativeAI is None:
            raise RuntimeError("Gemini provider selected but langchain-google-genai is not installed")
        kwargs = {
            "model": resolved_model,
            "temperature": 0,
        }
        api_key = str(settings.get("gemini_api_key", "") or os.getenv("GOOGLE_API_KEY", "")).strip()
        if api_key:
            kwargs["google_api_key"] = api_key
        return ChatGoogleGenerativeAI(**kwargs)
    if provider == "groq":
        if ChatGroq is None:
            raise RuntimeError("Groq provider selected but langchain-groq is not installed")
        kwargs = {
            "model": resolved_model,
            "temperature": 0,
        }
        api_key = str(settings.get("groq_api_key", "") or os.getenv("GROQ_API_KEY", "")).strip()
        if api_key:
            kwargs["api_key"] = api_key
        return ChatGroq(**kwargs)
    return ChatOllama(
        model=resolved_model,
        base_url=str(settings.get("ollama_url", "http://localhost:11434") or "http://localhost:11434"),
        temperature=0,
    )


def bind_tool_calling_model(model: str, tools: list, node_role: str = "orchestrator"):
    settings = load_settings()
    resolved_model = _resolve_model(settings, model, node_role)
    chat_model = _build_chat_model(resolved_model, node_role)
    try:
        return chat_model.bind_tools(tools)
    except NotImplementedError:
        logger.warning(
            "tool_calling_not_supported provider=%s node=%s model=%s",
            _provider_for_node(settings, node_role),
            node_role,
            resolved_model,
        )
        for key, value in {
            "tool_calling_disabled": True,
            "tool_calling_provider": _provider_for_node(settings, node_role),
            "tool_calling_model": resolved_model,
        }.items():
            try:
                setattr(chat_model, key, value)
            except Exception:
                try:
                    object.__setattr__(chat_model, key, value)
                except Exception:
                    pass
        return chat_model


def invoke_model(
    model: str,
    prompt: str,
    stream: bool = False,
    callback: Callable[[str], None] | None = None,
    node_role: str = "unknown",
) -> str:
    settings = load_settings()
    provider = _provider_for_node(settings, node_role)
    resolved_model = _resolve_model(settings, model, node_role)

    if provider == "ollama":
        return invoke_ollama(resolved_model, prompt, stream=stream, callback=callback, node_role=node_role)

    llm = _build_chat_model(resolved_model, node_role)
    infer_start = time.perf_counter()
    logger.info("llm_infer_start provider=%s node=%s model=%s stream=%s", provider, node_role, resolved_model, stream)
    text_chunks: list[str] = []
    try:
        if stream:
            for chunk in llm.stream([HumanMessage(content=prompt)]):
                text = _coerce_response_text(getattr(chunk, "content", ""))
                if not text:
                    continue
                text_chunks.append(text)
                if callback:
                    callback(text)
        else:
            response = llm.invoke([HumanMessage(content=prompt)])
            text_chunks.append(_coerce_response_text(getattr(response, "content", "")))
    finally:
        infer_ms = int((time.perf_counter() - infer_start) * 1000)
        logger.info("llm_infer_end provider=%s node=%s model=%s infer_ms=%s", provider, node_role, resolved_model, infer_ms)
    return "".join(text_chunks).strip()


def invoke_ollama(
    model: str,
    prompt: str,
    stream: bool = False,
    callback: Callable[[str], None] | None = None,
    node_role: str = "unknown",
) -> str:
    settings = load_settings()
    base_url = settings.get("ollama_url", "http://localhost:11434").rstrip("/")
    timeout_seconds = int(settings.get("llm_timeout_seconds", 90))
    keep_alive = int(settings.get("ollama_keep_alive", 0))
    payload = {"model": model, "prompt": prompt, "stream": stream}
    if keep_alive > 0:
        payload["keep_alive"] = keep_alive
    text_chunks: list[str] = []
    infer_start = time.perf_counter()
    logger.info("ollama_infer_start node=%s model=%s stream=%s", node_role, model, stream)
    try:
        if stream:
            with requests.post(f"{base_url}/api/generate", json=payload, stream=True, timeout=timeout_seconds) as res:
                res.raise_for_status()
                for line in res.iter_lines():
                    if not line:
                        continue
                    item = json.loads(line.decode("utf-8"))
                    chunk = item.get("response", "")
                    if chunk:
                        text_chunks.append(chunk)
                        if callback:
                            callback(chunk)
                    if item.get("done"):
                        break
        else:
            res = requests.post(f"{base_url}/api/generate", json=payload, timeout=timeout_seconds)
            res.raise_for_status()
            text_chunks.append(res.json().get("response", ""))
    finally:
        infer_ms = int((time.perf_counter() - infer_start) * 1000)
        logger.info("ollama_infer_end node=%s model=%s infer_ms=%s", node_role, model, infer_ms)
        if keep_alive <= 0:
            unload_model(model)
            logger.info("ollama_unload node=%s model=%s keep_alive=0", node_role, model)
    return "".join(text_chunks).strip()


def unload_model(model: str):
    settings = load_settings()
    base_url = settings.get("ollama_url", "http://localhost:11434").rstrip("/")
    try:
        requests.post(
            f"{base_url}/api/generate",
            json={"model": model, "prompt": "", "keep_alive": 0},
            timeout=10,
        )
    except Exception:
        pass


def unload_if_ollama(model: str, node_role: str = "unknown"):
    settings = load_settings()
    if _provider_for_node(settings, node_role) != "ollama":
        return
    unload_model(model)
    logger.info("ollama_unload node=%s model=%s keep_alive=0", node_role, model)


def runtime_provider_status() -> dict:
    settings = load_settings()
    llm_mode = str(settings.get("llm_mode", "advanced") or "advanced").strip().lower()
    openai_key = bool(str(settings.get("openai_api_key", "") or os.getenv("OPENAI_API_KEY", "")).strip())
    anthropic_key = bool(str(settings.get("anthropic_api_key", "") or os.getenv("ANTHROPIC_API_KEY", "")).strip())
    gemini_key = bool(str(settings.get("gemini_api_key", "") or os.getenv("GOOGLE_API_KEY", "")).strip())
    groq_key = bool(str(settings.get("groq_api_key", "") or os.getenv("GROQ_API_KEY", "")).strip())

    def _node_ready(role: str) -> dict:
        provider = _provider_for_node(settings, role)
        model = _resolve_model(settings, None, role)
        if provider == "ollama":
            return {"provider": provider, "model": model, "runtime_ready": True, "status": "configured"}
        if provider == "openai":
            ready = ChatOpenAI is not None and openai_key
            return {
                "provider": provider,
                "model": model,
                "runtime_ready": ready,
                "status": "configured" if ready else "degraded",
                "has_package": ChatOpenAI is not None,
                "has_api_key": openai_key,
            }
        if provider == "anthropic":
            ready = ChatAnthropic is not None and anthropic_key
            return {
                "provider": provider,
                "model": model,
                "runtime_ready": ready,
                "status": "configured" if ready else "degraded",
                "has_package": ChatAnthropic is not None,
                "has_api_key": anthropic_key,
            }
        if provider == "gemini":
            ready = ChatGoogleGenerativeAI is not None and gemini_key
            return {
                "provider": provider,
                "model": model,
                "runtime_ready": ready,
                "status": "configured" if ready else "degraded",
                "has_package": ChatGoogleGenerativeAI is not None,
                "has_api_key": gemini_key,
            }
        if provider == "groq":
            ready = ChatGroq is not None and groq_key
            return {
                "provider": provider,
                "model": model,
                "runtime_ready": ready,
                "status": "configured" if ready else "degraded",
                "has_package": ChatGroq is not None,
                "has_api_key": groq_key,
            }
        return {"provider": provider, "model": model, "runtime_ready": False, "status": "degraded"}

    nodes = {
        "orchestrator": _node_ready("orchestrator"),
        "generator": _node_ready("generator"),
        "judge": _node_ready("judge"),
    }
    all_ready = all(node.get("runtime_ready") for node in nodes.values())
    return {
        "status": "configured" if all_ready else "degraded",
        "mode": llm_mode,
        "unified": {
            "provider": str(settings.get("unified_provider", "") or ""),
            "model": str(settings.get("unified_model", "") or ""),
        },
        "global_credentials": {
            "openai_api_key": openai_key,
            "anthropic_api_key": anthropic_key,
            "gemini_api_key": gemini_key,
            "groq_api_key": groq_key,
            "ollama_url": str(settings.get("ollama_url", "") or ""),
        },
        "nodes": nodes,
    }


def generate_sql_prompt(question: str, schema_context: str, metric_context: str, conversation_context: str, hints_context: str = "") -> str:
    hints_section = f"\nColumn hints (enum values, descriptions):\n{hints_context}" if hints_context.strip() else ""
    return f"""Bạn là Kur SQL Generator cho Trino.
Quy tắc:
- Chỉ trả về SQL
- Chỉ SELECT, chỉ đọc
- Chỉ dùng SELECT DISTINCT khi câu hỏi yêu cầu giá trị duy nhất (ví dụ: "giá trị nào", "unique", "distinct")
- Không dùng alias của SELECT trong WHERE/ORDER BY của cùng SELECT; cần thì dùng subquery/CTE
- Với window/ranking, ưu tiên CTE rồi lọc rank ở SELECT ngoài
- Dùng hàm ngày tương thích Trino; 90 ngày gần nhất: date_add('day', -90, current_date)
- Ví dụ mẫu: WITH ranked AS (...) SELECT ... FROM ranked WHERE rank <= 5
- Chỉ dùng cột có trong schema context
- Khi Gợi ý metric không rỗng: BẮT BUỘC dùng formula của metric làm aggregation expression. KHÔNG được thay bằng công thức tự suy ra. KHÔNG dùng bảng khác cho phép tính đó.
- Metric cung cấp formula (aggregation expression), không phải tên bảng — tự build FROM/JOIN từ schema context và caveats.
- Khi metric có caveats: áp dụng bắt buộc. VD: "bắt buộc JOIN order_items với products" → phải JOIN. "dùng cột gross_amount" → dùng đúng cột đó.
- Column hints cung cấp giá trị enum hợp lệ — PHẢI dùng đúng giá trị đó trong WHERE clause

Hội thoại:
{conversation_context}

Gợi ý metric:
{metric_context}

Ngữ cảnh schema:
{schema_context}{hints_section}

Câu hỏi:
{question}
"""


def summarize_result_prompt(question: str, executed_sql: str, columns: list[str], masked_rows: list[dict]) -> str:
    return (
        "Bạn là Judge node. Tóm tắt kết quả thật ngắn, bám sát dữ liệu đã thực thi, không suy diễn.\n"
        "Bắt buộc dựa trên SQL đã chạy và kết quả dữ liệu.\n"
        "Tuyệt đối không đề xuất thêm SQL mới.\n"
        f"Câu hỏi: {question}\nSQL đã chạy: {executed_sql}\nCột: {columns}\nMẫu dữ liệu đã che: {masked_rows}\n"
    )
