"""Tests for FastAPI endpoints, real CSV/Excel exports, and FastMCP server tools."""

from __future__ import annotations

import io
from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient

from app.agent.graph import DataAnalystAgent
from app.backend.main import create_app
from app.mcp import server as mcp_server
from tests.conftest import DeterministicTestLLM


def test_fastapi_endpoints_end_to_end(isolated_settings, demo_manager, rag_index, history_store) -> None:
    llm = DeterministicTestLLM()
    agent = DataAnalystAgent(
        settings=isolated_settings,
        manager=demo_manager,
        rag_index=rag_index,
        history_store=history_store,
        llm_override=llm,
        in_memory_checkpointer=True,
    )

    with (
        patch("app.backend.main.get_settings", return_value=isolated_settings),
        patch("app.backend.main.clear_settings_cache", return_value=None),
        patch("app.backend.main.get_data_source_manager", return_value=demo_manager),
        patch("app.backend.main.get_schema_rag_index", return_value=rag_index),
        patch("app.backend.main.get_history_store", return_value=history_store),
        patch("app.backend.main.get_analyst_agent", return_value=agent),
        patch("app.tools.sql_tool.get_data_source_manager", return_value=demo_manager),
        patch("app.tools.sql_tool.get_settings", return_value=isolated_settings),
    ):
        app = create_app()
        client = TestClient(app)

        # Health & Settings
        r_health = client.get("/health")
        assert r_health.status_code == 200
        assert r_health.json()["status"] == "ok"

        r_set = client.get("/settings")
        assert r_set.status_code == 200
        # Secret masking check
        assert "gsk_test_placeholder" not in r_set.text

        # Data sources & Schema
        r_sources = client.get("/data-sources")
        assert r_sources.status_code == 200
        assert any(s["source_id"] == "demo_ecommerce" for s in r_sources.json())

        r_schema = client.get("/schema?source_id=demo_ecommerce")
        assert r_schema.status_code == 200
        assert len(r_schema.json()["tables"]) == 5

        # Upload CSV via API
        r_upload = client.post(
            "/data-sources/upload",
            files={"file": ("api_test.csv", b"item,sales\nPen,120\nBook,340\n", "text/csv")},
        )
        assert r_upload.status_code == 200
        up_id = r_upload.json()["source_id"]

        # Safe SQL & Blocked SQL via /run-sql
        r_sql_ok = client.post("/run-sql", json={"sql": "SELECT SUM(sales) AS s FROM api_test", "source_id": up_id})
        assert r_sql_ok.status_code == 200
        assert r_sql_ok.json()["success"] is True
        assert r_sql_ok.json()["rows"][0]["s"] == 460

        r_sql_bad = client.post("/run-sql", json={"sql": "DELETE FROM api_test", "source_id": up_id})
        assert r_sql_bad.status_code == 200
        assert r_sql_bad.json()["success"] is False

        # Delete uploaded source
        r_del = client.delete(f"/data-sources/{up_id}")
        assert r_del.status_code == 200

        # Ask & /run endpoints
        r_ask = client.post("/ask", json={"question": "Which 5 products generated the most revenue?", "session_id": "api_s1"})
        assert r_ask.status_code == 200
        ask_json = r_ask.json()
        assert ask_json["row_count"] == 5

        r_run = client.post("/run", json={"question": "What is our average order value?", "session_id": "api_s1"})
        assert r_run.status_code == 200
        assert r_run.json()["row_count"] == 1

        # History endpoints
        r_hist = client.get("/history?session_id=api_s1")
        assert r_hist.status_code == 200
        assert len(r_hist.json()) == 2

        # Export CSV & Excel
        r_exp_csv = client.post(
            "/export",
            json={"format": "csv", "columns": ask_json["columns"], "rows": ask_json["rows"]},
        )
        assert r_exp_csv.status_code == 200
        df_csv = pd.read_csv(io.BytesIO(r_exp_csv.content))
        assert len(df_csv) == 5

        r_exp_xlsx = client.post(
            "/export",
            json={"format": "excel", "columns": ask_json["columns"], "rows": ask_json["rows"]},
        )
        assert r_exp_xlsx.status_code == 200
        df_xlsx = pd.read_excel(io.BytesIO(r_exp_xlsx.content))
        assert len(df_xlsx) == 5

        # Clear history
        r_clr = client.delete("/history/api_s1")
        assert r_clr.status_code == 200
        assert r_clr.json()["deleted_entries"] == 2


def test_mcp_server_tools(isolated_settings, demo_manager, rag_index, history_store) -> None:
    llm = DeterministicTestLLM()
    agent = DataAnalystAgent(
        settings=isolated_settings,
        manager=demo_manager,
        rag_index=rag_index,
        history_store=history_store,
        llm_override=llm,
        in_memory_checkpointer=True,
    )

    tool_names = {t.name for t in mcp_server.mcp._tool_manager.list_tools()}
    assert {"ask_data", "describe_schema", "run_readonly_sql"}.issubset(tool_names)

    with (
        patch("app.mcp.server.get_data_source_manager", return_value=demo_manager),
        patch("app.mcp.server.get_analyst_agent", return_value=agent),
        patch("app.tools.sql_tool.get_data_source_manager", return_value=demo_manager),
        patch("app.tools.sql_tool.get_settings", return_value=isolated_settings),
    ):
        schema_res = mcp_server.describe_schema("demo_ecommerce")
        assert "selected_schema" in schema_res
        assert len(schema_res["selected_schema"]["tables"]) == 5

        sql_ok = mcp_server.run_readonly_sql("SELECT COUNT(*) AS c FROM customers", "demo_ecommerce")
        assert sql_ok["success"] is True
        assert sql_ok["rows"][0]["c"] == 120

        sql_bad = mcp_server.run_readonly_sql("DROP TABLE customers", "demo_ecommerce")
        assert sql_bad["success"] is False

        ask_res = mcp_server.ask_data("What is our total revenue?", source_id="demo_ecommerce")
        assert ask_res["row_count"] == 1
        assert ask_res["is_demo_data"] is True
