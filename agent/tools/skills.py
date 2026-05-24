"""Legacy shim kept for compatibility.

Kur no longer uses skill-folder prompt injection in runtime flow.
"""


def load_skill(_: str) -> str:
    return ""


def list_skills() -> list[str]:
    return []
