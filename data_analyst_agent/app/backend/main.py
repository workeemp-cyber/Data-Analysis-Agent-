"""
FastAPI Backend Service for the RiSE Data Analyst Agent.

Provides typed Pydantic endpoints with OpenAPI documentation for:
- Health & Settings (secrets masked)
- Data Source Uploads (CSV / Excel) & Database Connections (SQLite / MySQL / PostgreSQL)
- Schema Discovery & ChromaDB RAG Refresh
- Natural-Language Analysis Agent (/ask and /run)
- Validated Read-Only SQL Execution (/run-sql)
- Session History Management (/history)
- Chart Type Re-rendering (/charts/render)
- Real CSV / Excel File Exports (/export)
- Editable Business Glossary (/glossary)
"""

from __future__ import annotations

import io
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.agent.graph import get_analyst_agent
from app.agent.history_store import get_history_store
from app.analysis.charts import build_chart_spec
from app.connectors.manager import get_data_source_manager
from app.models.schemas import (
    AskRequest,
    AskResponse,
    ChartRenderRequest,
    ChartSpec,
    ConnectDatabaseRequest,
    DatabaseSchema,
    DataSourceInfo,
    ExportRequest,
    HealthResponse,
    HistoryEntry,
    RunSQLRequest,
    SQLExecutionResult,
)
from app.rag.schema_index import get_schema_rag_index
from app.tools.sql_tool import execute_readonly_sql
from app.utils.config import (
    clear_settings_cache,
    get_settings,
    load_glossary,
    mask_secret,
    save_glossary,
)
from app.utils.exporters import export_to_csv_bytes, export_to_excel_bytes
from app.utils.tracing import get_tracing_manager


class GlossaryPayload(BaseModel):
    """Request body wrapper for replacing business glossary definitions."""

    terms: list[dict[str, Any]]


def create_app() -> FastAPI:
    """Build and configure the FastAPI application with all REST routes."""
    settings = get_settings()
    app = FastAPI(
        title=settings.app.name,
        version=settings.app.version,
        description=settings.app.description,
        docs_url="/docs",
        redoc_url="/redoc",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", response_model=HealthResponse, tags=["System"])
    def health() -> HealthResponse:
        cfg = get_settings()
        mgr = get_data_source_manager()
        tracing = get_tracing_manager()
        return HealthResponse(
            status="ok",
            app_name=cfg.app.name,
            version=cfg.app.version,
            groq_configured=cfg.is_groq_configured,
            groq_model=cfg.groq_model,
            langfuse_enabled=tracing.enabled,
            active_sources=len(mgr.list_sources()),
            default_source_id=cfg.app.default_source_id,
        )

    @app.get("/settings", tags=["System"])
    def get_public_settings() -> dict[str, Any]:
        """Expose non-secret configuration and agent limits for the Settings page."""
        cfg = get_settings()
        tracing = get_tracing_manager()
        return {
            "app_name": cfg.app.name,
            "version": cfg.app.version,
            "llm": {
                "provider": cfg.llm.provider,
                "model": cfg.groq_model,
                "temperature": cfg.llm_temperature,
                "max_tokens": cfg.llm.max_tokens,
                "groq_api_key_configured": cfg.is_groq_configured,
                "groq_api_key_masked": mask_secret(cfg.groq_api_key),
            },
            "agent": cfg.agent.model_dump(),
            "rag": cfg.rag.model_dump(),
            "sql_security": {
                "max_rows": cfg.sql_security.max_rows,
                "query_timeout_seconds": cfg.sql_security.query_timeout_seconds,
                "allow_multiple_statements": cfg.sql_security.allow_multiple_statements,
                "allowed_statements": cfg.sql_security.allowed_statements,
                "read_only_enforced": True,
            },
            "python_sandbox": cfg.python_sandbox.model_dump(),
            "tracing": {
                "langfuse_enabled": tracing.enabled,
                "status": tracing.status_message,
                "langfuse_host": cfg.langfuse_host,
                "public_key_masked": mask_secret(cfg.langfuse_public_key),
            },
            "sample_questions": cfg.sample_questions,
        }

    @app.get("/data-sources", response_model=list[DataSourceInfo], tags=["Data Sources"])
    def list_data_sources() -> list[DataSourceInfo]:
        return get_data_source_manager().list_sources()

    def _index_source_schema(mgr, source_id: str) -> None:
        schema = mgr.discover_schema(source_id, force_refresh=True)
        get_schema_rag_index().index_schema(schema, force=True)

    @app.post("/data-sources/upload", response_model=DataSourceInfo, tags=["Data Sources"])
    async def upload_data_source(
        file: UploadFile = File(...),
        display_name: str | None = Form(default=None),
    ) -> DataSourceInfo:
        content = await file.read()
        mgr = get_data_source_manager()
        try:
            info = mgr.upload_spreadsheet(
                filename=file.filename or "dataset.csv",
                content=content,
                display_name=display_name,
            )
            _index_source_schema(mgr, info.source_id)
            return info
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Upload failed: {exc}") from exc

    @app.post("/data-sources/connect", response_model=DataSourceInfo, tags=["Data Sources"])
    def connect_data_source(req: ConnectDatabaseRequest) -> DataSourceInfo:
        mgr = get_data_source_manager()
        try:
            info = mgr.connect_database(req)
            _index_source_schema(mgr, info.source_id)
            return info
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Connection failed: {exc}") from exc

    @app.delete("/data-sources/{source_id}", tags=["Data Sources"])
    def disconnect_data_source(source_id: str) -> dict[str, Any]:
        mgr = get_data_source_manager()
        try:
            mgr.remove_source(source_id)
            return {"deleted": True, "source_id": source_id}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/schema", response_model=DatabaseSchema, tags=["Schema"])
    def get_schema(
        source_id: str | None = Query(default=None),
        refresh: bool = Query(default=False),
    ) -> DatabaseSchema:
        mgr = get_data_source_manager()
        try:
            schema = mgr.discover_schema(source_id=source_id, force_refresh=refresh)
            if refresh:
                get_schema_rag_index().index_schema(schema, force=True)
            return schema
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Schema inspection failed: {exc}") from exc

    def _run_agent(req: AskRequest) -> AskResponse:
        # Refresh settings cache so updated .env model/key values take effect cleanly
        clear_settings_cache()
        return get_analyst_agent().run(req)

    @app.post("/ask", response_model=AskResponse, tags=["Analyst Agent"])
    def ask_question(req: AskRequest) -> AskResponse:
        """Primary UI endpoint for natural-language analytical questions."""
        return _run_agent(req)

    @app.post("/run", response_model=AskResponse, tags=["Analyst Agent"])
    def run_agent_standard(req: AskRequest) -> AskResponse:
        """Standard RiSE reusable agent entrypoint (`POST /run`)."""
        return _run_agent(req)

    @app.post("/run-sql", response_model=SQLExecutionResult, tags=["SQL Tool"])
    def run_readonly_sql_endpoint(req: RunSQLRequest) -> SQLExecutionResult:
        res = execute_readonly_sql(
            sql=req.sql,
            source_id=req.source_id,
            max_rows=req.max_rows,
        )
        return res

    @app.get("/history", response_model=list[HistoryEntry], tags=["History"])
    def get_history(
        session_id: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> list[HistoryEntry]:
        return get_history_store().get_history(session_id=session_id, limit=limit)

    @app.get("/history/sessions", tags=["History"])
    def list_sessions() -> list[dict[str, Any]]:
        return get_history_store().list_sessions()

    @app.delete("/history/{session_id}", tags=["History"])
    def clear_session_history(session_id: str) -> dict[str, Any]:
        deleted = get_history_store().clear_session(session_id)
        return {"session_id": session_id, "deleted_entries": deleted}

    @app.post("/charts/render", response_model=ChartSpec, tags=["Visualizations"])
    def render_chart(req: ChartRenderRequest) -> ChartSpec:
        return build_chart_spec(
            columns=req.columns,
            rows=req.rows,
            question=req.question,
            preferred_chart=req.chart_type,
            title=req.title,
        )

    @app.post("/export", tags=["Exports"])
    def export_results(req: ExportRequest) -> StreamingResponse:
        if req.format == "csv":
            data = export_to_csv_bytes(req.columns, req.rows)
            media_type = "text/csv; charset=utf-8"
            ext = "csv"
        else:
            data = export_to_excel_bytes(req.columns, req.rows)
            media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            ext = "xlsx"

        safe_prefix = "".join(c if c.isalnum() or c in "-_" else "_" for c in req.filename_prefix)[:40] or "results"
        return StreamingResponse(
            io.BytesIO(data),
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="{safe_prefix}.{ext}"'},
        )

    @app.get("/glossary", tags=["RAG & Glossary"])
    def get_glossary() -> dict[str, Any]:
        return {"terms": load_glossary()}

    @app.put("/glossary", tags=["RAG & Glossary"])
    def update_glossary(payload: GlossaryPayload) -> dict[str, Any]:
        save_glossary(payload.terms)
        count = get_schema_rag_index().index_glossary()
        return {"updated": True, "indexed_terms": count}

    return app


app = create_app()
