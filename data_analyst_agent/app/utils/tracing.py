"""
Optional Langfuse observability helper.

Works seamlessly whether Langfuse is configured or disabled.
Supports tracking agent spans, SQL generations, retries, token counts, and errors.
"""

from __future__ import annotations

import time
from contextlib import contextmanager
from typing import Any, Iterator

from app.utils.config import get_settings
from app.utils.logging import get_logger

logger = get_logger(__name__)


class TracingManager:
    """Lightweight wrapper over Langfuse that degrades cleanly to local timing spans."""

    def __init__(self) -> None:
        self._client: Any = None
        self._enabled: bool = False
        self._init_error: str | None = None
        self._initialize()

    def _initialize(self) -> None:
        settings = get_settings()
        if not settings.is_langfuse_configured:
            self._enabled = False
            return
        try:
            from langfuse import Langfuse  # type: ignore

            self._client = Langfuse(
                public_key=settings.langfuse_public_key,
                secret_key=settings.langfuse_secret_key,
                host=settings.langfuse_host,
            )
            self._enabled = True
            logger.info("Langfuse tracing initialized (%s)", settings.langfuse_host)
        except Exception as exc:
            self._enabled = False
            self._init_error = str(exc)
            logger.warning("Langfuse disabled due to initialization error: %s", exc)

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def status_message(self) -> str:
        settings = get_settings()
        if self._enabled:
            return f"Connected ({settings.langfuse_host})"
        if self._init_error:
            return f"Configured but inactive: {self._init_error}"
        return "Not configured (optional)"

    @contextmanager
    def trace_run(
        self,
        name: str,
        session_id: str,
        user_input: str,
        metadata: dict[str, Any] | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Track a top-level agent or API execution run."""
        trace_obj: Any = None
        start = time.perf_counter()
        summary: dict[str, Any] = {
            "trace_id": None,
            "events": [],
            "duration_ms": 0.0,
            "langfuse_enabled": self._enabled,
        }
        if self._enabled and self._client is not None:
            try:
                if hasattr(self._client, "trace"):
                    trace_obj = self._client.trace(
                        name=name,
                        session_id=session_id,
                        input=user_input,
                        metadata=metadata or {},
                    )
                    summary["trace_id"] = getattr(trace_obj, "id", None)
            except Exception as exc:
                logger.debug("Langfuse trace creation skipped: %s", exc)

        try:
            yield {"trace": trace_obj, "summary": summary}
        finally:
            summary["duration_ms"] = round((time.perf_counter() - start) * 1000, 2)
            if self._enabled and self._client is not None:
                try:
                    self._client.flush()
                except Exception:
                    pass

    def log_event(
        self,
        trace_ctx: dict[str, Any] | None,
        step_name: str,
        payload: dict[str, Any] | None = None,
    ) -> None:
        """Record an agent stage, SQL retry, or tool outcome."""
        if trace_ctx is None:
            return
        summary = trace_ctx.get("summary")
        if isinstance(summary, dict):
            summary.setdefault("events", []).append(
                {"step": step_name, **(payload or {})}
            )
        trace_obj = trace_ctx.get("trace")
        if trace_obj is not None and hasattr(trace_obj, "span"):
            try:
                span = trace_obj.span(name=step_name, input=payload or {})
                if hasattr(span, "end"):
                    span.end(output=payload or {})
            except Exception:
                pass


_tracing_manager: TracingManager | None = None


def get_tracing_manager() -> TracingManager:
    """Return the singleton TracingManager (Langfuse if configured, local timer otherwise)."""
    global _tracing_manager
    if _tracing_manager is None:
        _tracing_manager = TracingManager()
    return _tracing_manager
