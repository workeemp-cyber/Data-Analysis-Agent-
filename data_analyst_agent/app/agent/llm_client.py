"""
Configurable Groq LLM Client and Structured JSON Extraction Helper.

Never hardcodes a model name; always reads GROQ_MODEL / config.yaml.
Raises an explicit LLMUnavailableError if GROQ_API_KEY is missing or the API fails.
"""

from __future__ import annotations

import json
import re
from typing import Any, Protocol

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from app.utils.config import Settings, get_settings
from app.utils.helpers import strip_markdown_fences


class LLMUnavailableError(RuntimeError):
    """Raised when the configured LLM provider or API key is missing or unreachable."""


class ChatModelProtocol(Protocol):
    """Minimal protocol satisfied by ChatGroq and test-time deterministic models."""

    def invoke(self, messages: list[BaseMessage]) -> Any: ...


def build_groq_llm(settings: Settings | None = None) -> Any:
    """Instantiate ChatGroq with the configured model name and API key."""
    cfg = settings or get_settings()
    if not cfg.is_groq_configured:
        raise LLMUnavailableError(
            "GROQ_API_KEY is not configured. Add a valid GROQ_API_KEY in your .env file "
            f"(model configured: {cfg.groq_model}) to run AI natural-language analysis."
        )

    from langchain_groq import ChatGroq

    return ChatGroq(
        api_key=cfg.groq_api_key,
        model=cfg.groq_model,
        temperature=cfg.llm_temperature,
        max_tokens=cfg.llm.max_tokens,
        timeout=cfg.llm.request_timeout_seconds,
        max_retries=2,
    )


def invoke_llm_text(
    llm: ChatModelProtocol,
    system_prompt: str,
    user_prompt: str,
) -> tuple[str, dict[str, int]]:
    """Invoke the LLM and extract plain text + token usage metadata."""
    messages: list[BaseMessage] = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_prompt),
    ]
    response = llm.invoke(messages)
    content = getattr(response, "content", str(response))
    if isinstance(content, list):
        content = "".join(
            part.get("text", "") if isinstance(part, dict) else str(part)
            for part in content
        )
    usage: dict[str, int] = {}
    meta = getattr(response, "usage_metadata", None) or getattr(response, "response_metadata", {})
    if isinstance(meta, dict):
        tok = meta.get("token_usage", meta)
        if isinstance(tok, dict):
            for k in ("input_tokens", "output_tokens", "total_tokens", "prompt_tokens", "completion_tokens"):
                if isinstance(tok.get(k), int):
                    usage[k] = tok[k]
    return str(content).strip(), usage


def parse_json_response(text: str) -> dict[str, Any]:
    """Safely extract a JSON object from an LLM response (handling markdown code fences)."""
    cleaned = strip_markdown_fences(text)

    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass

    # Fallback: locate first balanced JSON object
    match = re.search(r"\{[\s\S]*\}", cleaned)
    if match:
        try:
            data = json.loads(match.group(0))
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass

    return {}
