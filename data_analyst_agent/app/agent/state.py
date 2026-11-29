"""
LangGraph Agent State Definition.
"""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class AnalystState(TypedDict, total=False):
    """Shared mutable state passed between LangGraph nodes during a query run."""

    # Conversational messages persisted via LangGraph checkpointing
    messages: Annotated[list[BaseMessage], add_messages]

    # Request context
    request_id: str
    session_id: str
    source_id: str
    source_name: str
    dialect: str
    is_demo_data: bool
    question: str
    preferred_chart: str
    include_python_analysis: bool

    # Planning & Guardrails
    intent: str
    rewritten_question: str
    needs_python: bool
    needs_chart: bool
    planned_chart_type: str
    reasoning_summary: str
    target_concepts: list[str]
    step_count: int
    blocked_reason: str | None

    # RAG Schema & Glossary context
    retrieved_tables: list[dict[str, Any]]
    retrieved_glossary: list[dict[str, Any]]
    retrieved_examples: list[dict[str, Any]]
    selected_tables: list[str]
    schema_prompt_text: str
    glossary_prompt_text: str
    examples_prompt_text: str

    # SQL generation, validation, execution & bounded retries
    generated_sql: str
    sql_validation_status: str
    sql_error: str | None
    sql_retries: int
    sql_correction_history: list[dict[str, str]]
    sql_columns: list[str]
    sql_rows: list[dict[str, Any]]
    sql_row_count: int
    sql_truncated: bool

    # Python analysis sandbox output
    python_result: dict[str, Any]

    # Visualization output
    chart_spec: dict[str, Any]

    # Final response & telemetry
    answer: str
    steps: list[dict[str, Any]]
    model_used: str
    token_usage: dict[str, int]
    error: str | None
