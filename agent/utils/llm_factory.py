"""Legacy shim kept for compatibility."""

from app.services import llm_runtime


def get_llm(model: str | None = None, tools: list | None = None, node_role: str = "generator"):
    return llm_runtime.bind_tool_calling_model(model or "", tools or [], node_role=node_role)
