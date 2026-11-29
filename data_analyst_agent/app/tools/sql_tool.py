"""
Safe Read-Only SQL Execution Tool.

Validates every query via `validate_sql` before opening a read-only database
connection, enforces execution timeout limits, caps returned rows, and never
commits writes.
"""

from __future__ import annotations

import time

from sqlalchemy import text

from app.connectors.manager import DataSourceManager, get_data_source_manager
from app.models.schemas import SQLExecutionResult
from app.security.sql_guard import validate_sql
from app.utils.config import Settings, get_settings
from app.utils.helpers import to_json_safe
from app.utils.logging import get_logger

logger = get_logger(__name__)


def execute_readonly_sql(
    sql: str,
    source_id: str | None = None,
    max_rows: int | None = None,
    manager: DataSourceManager | None = None,
    settings: Settings | None = None,
) -> SQLExecutionResult:
    """Validate and safely execute a read-only SQL query against the selected source."""
    cfg = settings or get_settings()
    mgr = manager or get_data_source_manager()
    row_cap = max_rows or cfg.sql_security.max_rows
    timeout_sec = float(cfg.sql_security.query_timeout_seconds)

    try:
        source_info = mgr.get_source_info(source_id)
    except Exception as exc:
        return SQLExecutionResult(
            success=False,
            sql=sql,
            error=str(exc),
        )

    validation = validate_sql(
        sql=sql,
        dialect=source_info.dialect,
        max_rows=row_cap,
        settings=cfg,
    )
    if not validation.is_valid:
        return SQLExecutionResult(
            success=False,
            sql=sql,
            error=f"SQL Security Validation Rejected Query: {validation.reason}",
            validation=validation,
        )

    query_to_run = validation.normalized_sql
    start = time.perf_counter()
    engine = None

    try:
        engine, _ = mgr.create_readonly_engine(source_info.source_id)
        with engine.connect() as conn:
            dialect = source_info.dialect.lower()

            # Apply engine-specific timeout & read-only session guards
            if dialect == "sqlite":
                # SQLite lacks native query timeout SQL; abort long queries cooperatively every 10k VM steps
                raw_conn = getattr(conn.connection, "driver_connection", None) or conn.connection
                deadline = time.perf_counter() + timeout_sec
                if hasattr(raw_conn, "set_progress_handler"):
                    raw_conn.set_progress_handler(
                        lambda: 1 if time.perf_counter() > deadline else 0,
                        10000,
                    )
            elif "postgres" in dialect:
                conn.execute(text(f"SET LOCAL statement_timeout = {int(timeout_sec * 1000)}"))
            elif "mysql" in dialect:
                try:
                    conn.execute(text("SET SESSION TRANSACTION READ ONLY"))
                except Exception:
                    pass
                try:
                    conn.execute(text(f"SET SESSION max_execution_time = {int(timeout_sec * 1000)}"))
                except Exception:
                    pass

            result = conn.execute(text(query_to_run))
            columns = list(result.keys())
            fetched = result.fetchmany(row_cap + 1)
            truncated = len(fetched) > row_cap
            rows_slice = fetched[:row_cap]

            rows = [
                {col: to_json_safe(val) for col, val in zip(columns, row)}
                for row in rows_slice
            ]
            elapsed_ms = round((time.perf_counter() - start) * 1000, 2)

            return SQLExecutionResult(
                success=True,
                sql=query_to_run,
                columns=columns,
                rows=rows,
                row_count=len(rows),
                truncated=truncated,
                execution_ms=elapsed_ms,
                validation=validation,
            )
    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.warning("SQL execution failed (%s ms): %s", elapsed_ms, exc)
        return SQLExecutionResult(
            success=False,
            sql=query_to_run,
            execution_ms=elapsed_ms,
            error=str(exc),
            validation=validation,
        )
    finally:
        if engine is not None:
            engine.dispose()
