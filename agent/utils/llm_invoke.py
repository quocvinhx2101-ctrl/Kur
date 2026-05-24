"""Legacy shim kept for compatibility."""

from app.services import llm_runtime


def invoke_with_timeout(model: str, prompt: str, **kwargs):
    return llm_runtime.invoke_model(model, prompt, **kwargs)
