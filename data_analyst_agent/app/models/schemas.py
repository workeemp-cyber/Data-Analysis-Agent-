"""
Pydantic data models shared across connectors, RAG, security, agent, API, and UI.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class SourceType(str, Enum):
    """Supported analytical dataset engines and file formats."""

    SQLITE = "sqlite"
    MYSQL = "mysql"
    POSTGRESQL = "postgresql"
    CSV = "csv"
    EXCEL = "excel"


class ChartType(str, Enum):
    """Supported Plotly chart and KPI visualization modes."""

    AUTO = "auto"
    BAR = "bar"
    LINE = "line"
    PIE = "pie"
    SCATTER = "scatter"
    KPI = "kpi"
    TABLE = "table"
    NONE = "none"


class DataSourceInfo(BaseModel):
    """Sanitized dataset metadata exposed to UI and MCP clients (excludes credentials)."""

    source_id: str
    name: str
    source_type: SourceType
    is_demo: bool = False
    status: str = "connected"
    dialect: str = "sqlite"
    table_count: int = 0
    description: str = ""
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    # Never expose raw connection strings or passwords to clients
    display_location: str = ""


class ColumnSchema(BaseModel):
    name: str
    data_type: str
    nullable: bool = True
    primary_key: bool = False
    foreign_keys: list[str] = Field(default_factory=list)
    description: str = ""


class TableSchema(BaseModel):
    table_name: str
    row_count: int | None = None
    description: str = ""
    columns: list[ColumnSchema] = Field(default_factory=list)
    sample_rows: list[dict[str, Any]] = Field(default_factory=list)


class DatabaseSchema(BaseModel):
    source_id: str
    source_name: str
    source_type: SourceType
    dialect: str
    is_demo: bool = False
    refreshed_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    tables: list[TableSchema] = Field(default_factory=list)


class ConnectDatabaseRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    source_type: SourceType
    # Either provide a safe SQLAlchemy DSN/path or host/port/db/user/password fields
    sqlite_path: str | None = None
    host: str | None = None
    port: int | None = None
    database: str | None = None
    username: str | None = None
    password: str | None = None
    connection_url: str | None = None
    description: str = ""


class SQLValidationResult(BaseModel):
    is_valid: bool
    normalized_sql: str = ""
    reason: str = ""
    blocked_tokens: list[str] = Field(default_factory=list)
    statement_type: str = ""


class SQLExecutionResult(BaseModel):
    success: bool
    sql: str
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    execution_ms: float = 0.0
    error: str | None = None
    validation: SQLValidationResult | None = None


class PythonAnalysisResult(BaseModel):
    executed: bool = False
    success: bool = False
    code: str = ""
    purpose: str = ""
    metrics: dict[str, Any] = Field(default_factory=dict)
    summary_notes: list[str] = Field(default_factory=list)
    transformed_rows: list[dict[str, Any]] = Field(default_factory=list)
    transformed_columns: list[str] = Field(default_factory=list)
    stdout: str = ""
    error: str | None = None
    execution_ms: float = 0.0


class ChartSpec(BaseModel):
    recommended: bool = False
    chart_type: ChartType = ChartType.NONE
    title: str = ""
    x_col: str | None = None
    y_col: str | None = None
    y_cols: list[str] = Field(default_factory=list)
    reason: str = ""
    plotly_figure_json: dict[str, Any] | None = None
    kpi_cards: list[dict[str, Any]] = Field(default_factory=list)


class RetrievedContext(BaseModel):
    tables: list[dict[str, Any]] = Field(default_factory=list)
    glossary_terms: list[dict[str, Any]] = Field(default_factory=list)
    sql_examples: list[dict[str, Any]] = Field(default_factory=list)


class AgentStepTrace(BaseModel):
    step: str
    status: str = "completed"
    detail: str = ""
    duration_ms: float = 0.0


class AskRequest(BaseModel):
    """Natural-language analytics request sent to FastAPI (`/ask`, `/run`) or MCP."""

    question: str = Field(..., min_length=1, max_length=2000)
    source_id: str | None = None
    session_id: str = Field(default="default", min_length=1, max_length=120)
    preferred_chart: ChartType = ChartType.AUTO
    include_python_analysis: bool = True


class AskResponse(BaseModel):
    """Complete agent response including answer, SQL, Python stats, chart spec, and trace."""

    request_id: str
    session_id: str
    source_id: str
    source_name: str
    is_demo_data: bool = False
    question: str
    rewritten_question: str = ""
    answer: str
    reasoning_summary: str = ""
    intent: str = ""
    generated_sql: str = ""
    sql_validation_status: str = ""
    sql_retries: int = 0
    sql_correction_history: list[dict[str, str]] = Field(default_factory=list)
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    retrieved_context: RetrievedContext = Field(default_factory=RetrievedContext)
    python_analysis: PythonAnalysisResult = Field(default_factory=PythonAnalysisResult)
    chart: ChartSpec = Field(default_factory=ChartSpec)
    steps: list[AgentStepTrace] = Field(default_factory=list)
    model_used: str = ""
    total_duration_ms: float = 0.0
    error: str | None = None
    trace_id: str | None = None


class RunSQLRequest(BaseModel):
    sql: str = Field(..., min_length=1, max_length=10000)
    source_id: str | None = None
    max_rows: int | None = Field(default=None, ge=1, le=5000)


class HistoryEntry(BaseModel):
    id: str
    session_id: str
    source_id: str
    source_name: str
    is_demo_data: bool = False
    question: str
    answer: str
    generated_sql: str = ""
    row_count: int = 0
    chart_type: str = "none"
    error: str | None = None
    created_at: str
    response_payload: dict[str, Any] = Field(default_factory=dict)


class ExportRequest(BaseModel):
    format: str = Field(..., pattern="^(csv|excel)$")
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    filename_prefix: str = "analysis_results"


class ChartRenderRequest(BaseModel):
    columns: list[str]
    rows: list[dict[str, Any]]
    chart_type: ChartType
    question: str = ""
    title: str = ""


class HealthResponse(BaseModel):
    status: str = "ok"
    app_name: str
    version: str
    groq_configured: bool
    groq_model: str
    langfuse_enabled: bool
    active_sources: int
    default_source_id: str
