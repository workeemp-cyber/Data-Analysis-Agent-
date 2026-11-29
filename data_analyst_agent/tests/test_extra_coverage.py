"""Additional unit tests covering database connection validation, API client, glossary updates, and LLM helpers."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from langchain_core.messages import AIMessage

from app.agent.llm_client import invoke_llm_text, parse_json_response
from app.frontend.api_client import AnalystAPIClient, BackendAPIError
from app.frontend.theme import get_theme_css
from app.models.schemas import ConnectDatabaseRequest, SourceType
from app.utils.config import mask_secret
from app.utils.tracing import TracingManager


def test_secret_masking_and_theme_css() -> None:
    assert mask_secret("") == "Not configured"
    assert mask_secret("short") == "*****"
    assert mask_secret("gsk_1234567890abcdef") == "gsk_...cdef"
    assert "#0F172A" in get_theme_css(dark_mode=True)
    assert "#F8FAFC" in get_theme_css(dark_mode=False)


def test_llm_json_parsing_and_invoke() -> None:
    class FakeLLM:
        def invoke(self, messages):
            msg = AIMessage(content="```json\n{\"sql\": \"SELECT 1\", \"ok\": true}\n```")
            msg.usage_metadata = {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}
            return msg

    text, usage = invoke_llm_text(FakeLLM(), "sys", "usr")
    parsed = parse_json_response(text)
    assert parsed["sql"] == "SELECT 1"
    assert usage["total_tokens"] == 15
    assert parse_json_response("prefix {\"a\": 2} suffix")["a"] == 2
    assert parse_json_response("not json at all") == {}


def test_sqlite_external_connect_and_error_handling(demo_manager, tmp_path: Path) -> None:
    ext_db = tmp_path / "external.db"
    conn = sqlite3.connect(str(ext_db))
    conn.execute("CREATE TABLE metrics (id INTEGER PRIMARY KEY, val REAL)")
    conn.execute("INSERT INTO metrics VALUES (1, 99.5)")
    conn.commit()
    conn.close()

    info = demo_manager.connect_database(
        ConnectDatabaseRequest(
            name="External Metrics",
            source_type=SourceType.SQLITE,
            sqlite_path=str(ext_db),
        )
    )
    assert info.source_type == SourceType.SQLITE
    assert info.table_count == 1
    assert demo_manager.remove_source(info.source_id) is True

    with pytest.raises(ValueError):
        demo_manager.connect_database(
            ConnectDatabaseRequest(
                name="Missing DB",
                source_type=SourceType.SQLITE,
                sqlite_path=str(tmp_path / "does_not_exist.db"),
            )
        )


def test_api_client_and_tracing_defaults(isolated_settings) -> None:
    tracer = TracingManager()
    with tracer.trace_run("unit_test", "s1", "hello") as ctx:
        tracer.log_event(ctx, "step1", {"k": "v"})
    assert ctx["summary"]["duration_ms"] >= 0

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.path == "/fail":
            return httpx.Response(400, json={"detail": "bad request"})
        return httpx.Response(200, json={})

    transport = httpx.MockTransport(handler)
    real_client_cls = httpx.Client

    with patch("app.frontend.api_client.httpx.Client", lambda **kw: real_client_cls(transport=transport, **kw)):
        api = AnalystAPIClient(base_url="http://testserver")
        assert api.health()["status"] == "ok"
        assert api.get_settings() == {}
        api.list_sources()
        api.get_schema("demo_ecommerce")
        api.ask("total revenue", "demo_ecommerce", "s1")
        api.run_sql("SELECT 1", "demo_ecommerce")
        api.get_history("s1")
        api.list_sessions()
        api.clear_session("s1")
        api.render_chart(["a"], [{"a": 1}], "kpi")
        api.export_data("csv", ["a"], [{"a": 1}])
        api.get_glossary()
        api.update_glossary([])
        with pytest.raises(BackendAPIError):
            api._request("GET", "/fail")
