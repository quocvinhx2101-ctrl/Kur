import json
import os
import time
from pathlib import Path

SETTINGS_PATH = Path(os.getenv("SETTINGS_PATH", "data/settings.json"))
STATE_DB_PATH = Path(os.getenv("STATE_DB_PATH", "data/kur_state.db"))
SEMANTIC_YAML_PATH = Path(os.getenv("SEMANTIC_YAML_PATH", "app/semantic/business_metrics.yaml"))
METADATA_HINTS_PATH = Path(os.getenv("METADATA_HINTS_PATH", "app/semantic/gravitino_metadata.yaml"))
NODE_PROVIDER_OPTIONS = ("ollama", "openai", "anthropic", "gemini", "groq")
LLM_MODE_OPTIONS = ("unified", "advanced")

DEFAULT_SETTINGS = {
    "auth_secret": os.getenv("AUTH_SECRET", "kur-dev-secret"),
    "auth_users": [
        {"username": os.getenv("ADMIN_USERNAME", "admin"), "password": os.getenv("ADMIN_PASSWORD", "admin123"), "role": "ADMIN"},
        {"username": os.getenv("USER_USERNAME", "user"), "password": os.getenv("USER_PASSWORD", "user123"), "role": "USER"},
    ],
    "trino_host": os.getenv("TRINO_HOST", "trino"),
    "trino_port": int(os.getenv("TRINO_PORT", "8080")),
    "trino_catalog": os.getenv("TRINO_CATALOG", "memory"),
    "trino_schema": os.getenv("TRINO_SCHEMA", "default"),
    "trino_user": os.getenv("TRINO_USER", "analyst"),
    "trino_http_scheme": os.getenv("TRINO_HTTP_SCHEME", "http"),
    "gravitino_url": os.getenv("GRAVITINO_URL", "http://gravitino:8090"),
    "gravitino_mcp_url": os.getenv("GRAVITINO_MCP_URL", "http://gravitino-mcp:8000/mcp"),
    "gravitino_ui_url": os.getenv("GRAVITINO_UI_URL", "http://localhost:8090"),
    "phoenix_ui_url": os.getenv("PHOENIX_UI_URL", "http://localhost:6006"),
    "trino_ui_url": os.getenv("TRINO_UI_URL", "http://localhost:8082"),
    "ollama_url": os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
    "openai_api_key": os.getenv("OPENAI_API_KEY", os.getenv("FALLBACK_OPENAI_API_KEY", "")),
    "anthropic_api_key": os.getenv("ANTHROPIC_API_KEY", os.getenv("FALLBACK_ANTHROPIC_API_KEY", "")),
    "gemini_api_key": os.getenv("GOOGLE_API_KEY", os.getenv("FALLBACK_GEMINI_API_KEY", "")),
    "groq_api_key": os.getenv("GROQ_API_KEY", os.getenv("FALLBACK_GROQ_API_KEY", "")),
    "llm_mode": os.getenv("LLM_MODE", "advanced"),
    "unified_provider": os.getenv("UNIFIED_PROVIDER", os.getenv("LLM_PROVIDER", "ollama")),
    "unified_model": os.getenv("UNIFIED_MODEL", os.getenv("GENERATOR_MODEL", "qwen2.5-coder:7b")),
    "orchestrator_provider": os.getenv("ORCHESTRATOR_PROVIDER", os.getenv("LLM_PROVIDER", "ollama")),
    "generator_provider": os.getenv("GENERATOR_PROVIDER", os.getenv("LLM_PROVIDER", "ollama")),
    "judge_provider": os.getenv("JUDGE_PROVIDER", os.getenv("LLM_PROVIDER", "ollama")),
    "orchestrator_model": os.getenv("ORCHESTRATOR_MODEL", "qwen2.5:3b"),
    "generator_model": os.getenv("GENERATOR_MODEL", "qwen2.5-coder:7b"),
    "judge_model": os.getenv("JUDGE_MODEL", "qwen2.5:1.5b"),
    "query_timeout": int(os.getenv("QUERY_TIMEOUT", "120")),
    "query_retry": int(os.getenv("QUERY_RETRY", "1")),
    "max_rows": int(os.getenv("MAX_ROWS", "500")),
    "pending_ttl_seconds": int(os.getenv("PENDING_TTL_SECONDS", "1800")),
    "llm_timeout_seconds": int(os.getenv("LLM_TIMEOUT_SECONDS", "90")),
    "language": os.getenv("LANGUAGE", "vi"),
}


def _migrate_legacy_settings(settings: dict) -> dict:
    migrated = dict(settings)
    legacy_provider = str(migrated.get("llm_provider", "") or "").strip().lower()
    if legacy_provider in NODE_PROVIDER_OPTIONS:
        migrated.setdefault("unified_provider", legacy_provider)
    if legacy_provider in NODE_PROVIDER_OPTIONS:
        migrated.setdefault("orchestrator_provider", legacy_provider)
        migrated.setdefault("generator_provider", legacy_provider)
        migrated.setdefault("judge_provider", legacy_provider)

    legacy_model = str(migrated.get("openai_model", "") or migrated.get("anthropic_model", "") or "").strip()
    if legacy_model:
        migrated.setdefault("unified_model", legacy_model)

    if not migrated.get("openai_api_key"):
        migrated["openai_api_key"] = str(migrated.get("fallback_openai_api_key", "") or "")
    if not migrated.get("anthropic_api_key"):
        migrated["anthropic_api_key"] = str(migrated.get("fallback_anthropic_api_key", "") or "")
    if not migrated.get("gemini_api_key"):
        migrated["gemini_api_key"] = str(migrated.get("fallback_gemini_api_key", "") or "")
    if not migrated.get("groq_api_key"):
        migrated["groq_api_key"] = str(migrated.get("fallback_groq_api_key", "") or "")

    llm_mode = str(migrated.get("llm_mode", "advanced") or "advanced").strip().lower()
    migrated["llm_mode"] = llm_mode if llm_mode in LLM_MODE_OPTIONS else "advanced"

    unified_provider = str(migrated.get("unified_provider", "ollama") or "ollama").strip().lower()
    migrated["unified_provider"] = unified_provider if unified_provider in NODE_PROVIDER_OPTIONS else "ollama"
    migrated["unified_model"] = str(migrated.get("unified_model", "qwen2.5-coder:7b") or "qwen2.5-coder:7b")

    for key in ("orchestrator_provider", "generator_provider", "judge_provider"):
        value = str(migrated.get(key, "ollama") or "ollama").strip().lower()
        migrated[key] = value if value in NODE_PROVIDER_OPTIONS else "ollama"
    return migrated


_settings_cache: dict | None = None
_settings_cache_ts: float = 0.0
_SETTINGS_CACHE_TTL = 5.0


def load_settings() -> dict:
    global _settings_cache, _settings_cache_ts
    now = time.monotonic()
    if _settings_cache is not None and (now - _settings_cache_ts) < _SETTINGS_CACHE_TTL:
        return dict(_settings_cache)
    try:
        if SETTINGS_PATH.exists():
            with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                saved = json.load(f)
            result = _migrate_legacy_settings({**DEFAULT_SETTINGS, **saved})
            _settings_cache = result
            _settings_cache_ts = now
            return dict(result)
    except Exception:
        pass
    result = _migrate_legacy_settings(dict(DEFAULT_SETTINGS))
    _settings_cache = result
    _settings_cache_ts = now
    return dict(result)


def invalidate_settings_cache():
    global _settings_cache, _settings_cache_ts
    _settings_cache = None
    _settings_cache_ts = 0.0


def save_settings(settings: dict):
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(settings, f, indent=2)
    invalidate_settings_cache()


def apply_settings(settings: dict):
    env_map = {
        "auth_secret": "AUTH_SECRET",
        "trino_host": "TRINO_HOST",
        "trino_port": "TRINO_PORT",
        "trino_catalog": "TRINO_CATALOG",
        "trino_schema": "TRINO_SCHEMA",
        "trino_user": "TRINO_USER",
        "trino_http_scheme": "TRINO_HTTP_SCHEME",
        "gravitino_url": "GRAVITINO_URL",
        "gravitino_mcp_url": "GRAVITINO_MCP_URL",
        "gravitino_ui_url": "GRAVITINO_UI_URL",
        "phoenix_ui_url": "PHOENIX_UI_URL",
        "trino_ui_url": "TRINO_UI_URL",
        "ollama_url": "OLLAMA_BASE_URL",
        "openai_api_key": "OPENAI_API_KEY",
        "anthropic_api_key": "ANTHROPIC_API_KEY",
        "gemini_api_key": "GOOGLE_API_KEY",
        "groq_api_key": "GROQ_API_KEY",
        "llm_mode": "LLM_MODE",
        "unified_provider": "UNIFIED_PROVIDER",
        "unified_model": "UNIFIED_MODEL",
        "orchestrator_provider": "ORCHESTRATOR_PROVIDER",
        "generator_provider": "GENERATOR_PROVIDER",
        "judge_provider": "JUDGE_PROVIDER",
        "orchestrator_model": "ORCHESTRATOR_MODEL",
        "generator_model": "GENERATOR_MODEL",
        "judge_model": "JUDGE_MODEL",
        "query_timeout": "QUERY_TIMEOUT",
        "query_retry": "QUERY_RETRY",
        "max_rows": "MAX_ROWS",
        "pending_ttl_seconds": "PENDING_TTL_SECONDS",
        "llm_timeout_seconds": "LLM_TIMEOUT_SECONDS",
        "language": "LANGUAGE",
    }
    for key, env_var in env_map.items():
        if key in settings and settings[key] is not None:
            os.environ[env_var] = str(settings[key])


def mask_key(key: str) -> str:
    if not key:
        return ""
    if len(key) < 8:
        return "•" * len(key)
    return key[:4] + "•" * (len(key) - 8) + key[-4:]
