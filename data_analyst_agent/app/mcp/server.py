"""
Independently Runnable FastMCP Server for the RiSE Data Analyst Agent.

Exposes three core tools required by the RiSE Capstone Specification:
1. ask_data          - Natural-language analytical question via LangGraph agent
2. describe_schema   - Data source discovery (tables, columns, types, PK/FK, samples)
3. run_readonly_sql  - Validated read-only SQL query execution with strict safety

Usage:
  Stdio (MCP Inspector / Claude Desktop):
    python -m app.mcp.server
  Streamable HTTP / SSE:
    python -m app.mcp.server --transport streamable-http --port 8001
"""

from __future__ import annotations

import argparse
from typing import Any

from mcp.server.fastmcp import FastMCP

from app.agent.graph import get_analyst_agent
from app.connectors.manager import get_data_source_manager
from app.models.schemas import AskRequest
from app.tools.sql_tool import execute_readonly_sql

mcp = FastMCP(
    "RiSE Data Analyst Agent",
    instructions=(
        "Autonomous read-only SQL + Pandas Data Analyst MCP server. "
        "Use describe_schema to inspect available datasets, ask_data to answer "
        "business questions with SQL/Python/charts, and run_readonly_sql for direct "
        "validated SELECT queries."
    ),
)


@mcp.tool()
def ask_data(
    question: str,
    source_id: str | None = None,
    session_id: str = "mcp_default",
    include_python_analysis: bool = True,
) -> dict[str, Any]:
    """
    Ask a natural-language analytical question over the connected database or spreadsheet.
    Runs the LangGraph Data Analyst Agent (schema RAG -> SQL generation -> validation ->
    read-only execution -> bounded self-correction -> Pandas sandbox -> Plotly chart -> explanation).
    """
    agent = get_analyst_agent()
    resp = agent.run(
        AskRequest(
            question=question,
            source_id=source_id,
            session_id=session_id,
            include_python_analysis=include_python_analysis,
        )
    )
    return {
        "request_id": resp.request_id,
        "session_id": resp.session_id,
        "source_id": resp.source_id,
        "source_name": resp.source_name,
        "is_demo_data": resp.is_demo_data,
        "answer": resp.answer,
        "reasoning_summary": resp.reasoning_summary,
        "generated_sql": resp.generated_sql,
        "sql_validation_status": resp.sql_validation_status,
        "sql_retries": resp.sql_retries,
        "row_count": resp.row_count,
        "columns": resp.columns,
        "rows_preview": resp.rows[:50],
        "truncated": resp.truncated,
        "python_metrics": resp.python_analysis.metrics,
        "python_notes": resp.python_analysis.summary_notes,
        "chart_type": resp.chart.chart_type.value,
        "chart_reason": resp.chart.reason,
        "model_used": resp.model_used,
        "total_duration_ms": resp.total_duration_ms,
        "error": resp.error,
    }


@mcp.tool()
def describe_schema(
    source_id: str | None = None,
    refresh: bool = False,
) -> dict[str, Any]:
    """
    Describe available data sources and inspect tables, columns, data types,
    primary/foreign keys, row counts, and sample records.
    """
    mgr = get_data_source_manager()
    sources = [s.model_dump() for s in mgr.list_sources()]
    try:
        schema = mgr.discover_schema(source_id=source_id, force_refresh=refresh)
        return {
            "available_sources": sources,
            "selected_schema": schema.model_dump(),
        }
    except Exception as exc:
        return {
            "available_sources": sources,
            "error": str(exc),
        }


@mcp.tool()
def run_readonly_sql(
    sql: str,
    source_id: str | None = None,
    max_rows: int = 100,
) -> dict[str, Any]:
    """
    Execute a strictly validated read-only SELECT / WITH SQL query against a connected source.
    Rejects INSERT, UPDATE, DELETE, DROP, ALTER, CREATE, TRUNCATE, and multi-statement queries.
    """
    res = execute_readonly_sql(
        sql=sql,
        source_id=source_id,
        max_rows=max_rows,
    )
    return res.model_dump()


def main() -> None:
    """CLI entrypoint supporting both stdio (local MCP clients) and streamable HTTP/SSE."""
    parser = argparse.ArgumentParser(description="Run the RiSE Data Analyst Agent MCP server.")
    parser.add_argument(
        "--transport",
        choices=["stdio", "sse", "streamable-http"],
        default="stdio",
        help="MCP transport protocol (default: stdio)",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args()

    if args.transport != "stdio":
        mcp.settings.host = args.host
        mcp.settings.port = args.port
    mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
