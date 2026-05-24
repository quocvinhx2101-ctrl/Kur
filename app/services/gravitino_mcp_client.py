import asyncio
import concurrent.futures
import json
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from app.core.config import load_settings


def _text_from_content_item(item: Any) -> str:
    if isinstance(item, str):
        return item
    text = getattr(item, "text", None)
    if text:
        return text
    data = getattr(item, "data", None)
    if data:
        return json.dumps(data, ensure_ascii=False)
    try:
        return json.dumps(item.model_dump(), ensure_ascii=False)
    except Exception:
        return str(item)


class GravitinoMCPClient:
    def __init__(self, url: str | None = None):
        settings = load_settings()
        self.url = (url or settings.get("gravitino_mcp_url") or "").rstrip("/")

    async def _with_session(self) -> ClientSession:
        raise RuntimeError("Use session context helpers only")

    async def _call_tool_async(self, name: str, arguments: dict | None = None) -> Any:
        if not self.url:
            raise RuntimeError("Missing Gravitino MCP URL")
        async with streamablehttp_client(self.url) as (read_stream, write_stream, _):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                result = await session.call_tool(name, arguments or {})
                return self._normalize_tool_result(result)

    async def _list_tools_async(self) -> list[dict]:
        if not self.url:
            raise RuntimeError("Missing Gravitino MCP URL")
        async with streamablehttp_client(self.url) as (read_stream, write_stream, _):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                result = await session.list_tools()
                tools = getattr(result, "tools", []) or []
                normalized = []
                for tool in tools:
                    normalized.append(
                        {
                            "name": getattr(tool, "name", ""),
                            "description": getattr(tool, "description", ""),
                            "inputSchema": getattr(tool, "inputSchema", {}),
                        }
                    )
                return normalized

    def list_tools(self) -> list[dict]:
        return _run_async_safely(self._list_tools_async())

    def call_tool(self, name: str, arguments: dict | None = None) -> Any:
        return _run_async_safely(self._call_tool_async(name, arguments))

    def _normalize_tool_result(self, result: Any) -> Any:
        structured = getattr(result, "structuredContent", None)
        if structured:
            return structured
        content = getattr(result, "content", None)
        if not content:
            try:
                return result.model_dump()
            except Exception:
                return result
        text_parts = [_text_from_content_item(item) for item in content]
        merged_text = "\n".join(part for part in text_parts if part).strip()
        try:
            return json.loads(merged_text)
        except Exception:
            return {"text": merged_text}


_MCP_EXECUTOR = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="mcp")


def _run_async_safely(coro):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    future = _MCP_EXECUTOR.submit(asyncio.run, coro)
    return future.result()
