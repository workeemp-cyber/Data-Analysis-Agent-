"""
Optional MCP Client for consuming external team MCP servers (e.g., RiSE Research Agent).
"""

from __future__ import annotations

import asyncio
from typing import Any

from app.utils.config import get_settings
from app.utils.logging import get_logger

logger = get_logger(__name__)


async def _call_remote_mcp_tool(server_url: str, tool_name: str, arguments: dict[str, Any]) -> str | None:
    """Invoke a tool on an external SSE MCP server, returning None cleanly on failure."""
    try:
        from mcp import ClientSession
        from mcp.client.sse import sse_client

        async with sse_client(server_url) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                result = await session.call_tool(tool_name, arguments=arguments)
                parts = [
                    getattr(item, "text", str(item))
                    for item in getattr(result, "content", [])
                ]
                return "\n".join(parts).strip() or None
    except Exception as exc:
        logger.debug("External MCP call skipped (%s): %s", server_url, exc)
        return None


def fetch_external_benchmark_if_configured(topic: str) -> str | None:
    """
    If RESEARCH_AGENT_MCP_URL is configured and the user asks for external market context,
    consume the Research Agent's `research_topic` MCP tool gracefully.
    """
    settings = get_settings()
    url = settings.research_agent_mcp_url.strip()
    if not url:
        return None
    try:
        return asyncio.run(_call_remote_mcp_tool(url, "research_topic", {"topic": topic}))
    except RuntimeError:
        # Already inside an event loop (e.g., FastAPI async route)
        return None
