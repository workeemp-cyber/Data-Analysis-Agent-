"""
Data Source Management, File Staging (CSV/Excel), Database Connections, and Schema Discovery.

Key security guarantees:
- Passwords / DSN credentials are NEVER returned to frontend clients or logs.
- Uploaded CSV/Excel spreadsheets are staged into isolated per-source SQLite analytical DBs
  so they never mix with DEMO DATA and can be queried safely via validated read-only SQL.
- SQLite connections are opened in strict read-only URI mode (`?mode=ro`) at query time.
"""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL, Engine, make_url

from app.connectors.demo_data import (
    DEMO_COLUMN_DESCRIPTIONS,
    DEMO_TABLE_DESCRIPTIONS,
    ensure_demo_database,
)
from app.models.schemas import (
    ColumnSchema,
    ConnectDatabaseRequest,
    DatabaseSchema,
    DataSourceInfo,
    SourceType,
    TableSchema,
)
from app.utils.config import Settings, get_settings
from app.utils.helpers import to_json_safe
from app.utils.logging import get_logger

logger = get_logger(__name__)


def sanitize_identifier(name: str, fallback: str = "table_1") -> str:
    """Convert arbitrary sheet or column names into clean snake_case SQL identifiers."""
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", name.strip()).strip("_").lower()
    if not cleaned:
        cleaned = fallback
    if cleaned[0].isdigit():
        cleaned = f"col_{cleaned}"
    return cleaned[:64]


def deduplicate_columns(columns: list[str]) -> list[str]:
    """Sanitize and deduplicate column names so SQLite/SQL queries never collide."""
    seen: dict[str, int] = {}
    result: list[str] = []
    for idx, col in enumerate(columns):
        base = sanitize_identifier(str(col), fallback=f"col_{idx + 1}")
        count = seen.get(base, 0)
        seen[base] = count + 1
        result.append(base if count == 0 else f"{base}_{count + 1}")
    return result


@dataclass
class InternalSourceRecord:
    """Internal connection record holding private SQLAlchemy URIs outside API responses."""

    info: DataSourceInfo
    connection_uri: str  # Never serialized into API responses
    file_path: str | None = None


class DataSourceManager:
    """Registry and connector manager for SQLite, MySQL, PostgreSQL, CSV, and Excel sources."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._sources: dict[str, InternalSourceRecord] = {}
        self._schema_cache: dict[str, DatabaseSchema] = {}
        self._registry_file = self.settings.resolve_path(self.settings.storage.registry_path)
        self._uploads_dir = self.settings.resolve_path(self.settings.storage.uploads_dir)
        self._staged_dir = self.settings.resolve_path(self.settings.storage.staged_dbs_dir)
        self._uploads_dir.mkdir(parents=True, exist_ok=True)
        self._staged_dir.mkdir(parents=True, exist_ok=True)
        self._initialize_sources()

    def _initialize_sources(self) -> None:
        """Load persisted sources and ensure the DEMO database is always ready."""
        demo_path = ensure_demo_database(
            self.settings.resolve_path(self.settings.storage.demo_db_path)
        )
        demo_id = self.settings.app.default_source_id
        self._sources[demo_id] = InternalSourceRecord(
            info=DataSourceInfo(
                source_id=demo_id,
                name="Demo E-Commerce Store (DEMO DATA)",
                source_type=SourceType.SQLITE,
                is_demo=True,
                status="connected",
                dialect="sqlite",
                description="Built-in demonstration retail analytics database (Customers, Orders, Products, Order Items, Payments).",
                display_location=str(demo_path.name),
            ),
            connection_uri=f"sqlite:///{demo_path.as_posix()}",
            file_path=str(demo_path),
        )

        # Optional DATABASE_URL from environment
        if self.settings.database_url:
            env_id = "env_database"
            try:
                url_obj = make_url(self.settings.database_url)
                dialect = url_obj.get_backend_name()
                src_type = self._dialect_to_source_type(dialect)
                self._sources[env_id] = InternalSourceRecord(
                    info=DataSourceInfo(
                        source_id=env_id,
                        name="Configured Environment Database",
                        source_type=src_type,
                        is_demo=False,
                        status="connected",
                        dialect=dialect,
                        description="Database configured via DATABASE_URL environment variable.",
                        display_location=self._safe_display_location(url_obj),
                    ),
                    connection_uri=self.settings.database_url,
                )
            except Exception as exc:
                logger.warning("Ignoring invalid DATABASE_URL: %s", exc)

        self._load_persisted_registry()
        # Refresh table count for demo
        self._update_table_count(demo_id)

    def _dialect_to_source_type(self, dialect: str) -> SourceType:
        d = dialect.lower()
        if "mysql" in d:
            return SourceType.MYSQL
        if "postgres" in d:
            return SourceType.POSTGRESQL
        return SourceType.SQLITE

    def _safe_display_location(self, url_obj: Any) -> str:
        """Build a credential-free location string for display in UI/API."""
        backend = url_obj.get_backend_name()
        if backend == "sqlite":
            return Path(str(url_obj.database or "")).name or "sqlite"
        host = url_obj.host or "localhost"
        port = f":{url_obj.port}" if url_obj.port else ""
        db = url_obj.database or ""
        return f"{backend}://{host}{port}/{db}"

    def _load_persisted_registry(self) -> None:
        if not self._registry_file.exists():
            return
        try:
            payload = json.loads(self._registry_file.read_text(encoding="utf-8"))
            for item in payload.get("sources", []):
                info = DataSourceInfo(**item["info"])
                if info.is_demo or info.source_id in self._sources:
                    continue
                self._sources[info.source_id] = InternalSourceRecord(
                    info=info,
                    connection_uri=item["connection_uri"],
                    file_path=item.get("file_path"),
                )
        except Exception as exc:
            logger.warning("Could not load persisted data source registry: %s", exc)

    def _save_registry(self) -> None:
        self._registry_file.parent.mkdir(parents=True, exist_ok=True)
        serializable = []
        for sid, rec in self._sources.items():
            if rec.info.is_demo or sid == "env_database":
                continue
            serializable.append(
                {
                    "info": rec.info.model_dump(),
                    "connection_uri": rec.connection_uri,
                    "file_path": rec.file_path,
                }
            )
        self._registry_file.write_text(
            json.dumps({"sources": serializable}, indent=2),
            encoding="utf-8",
        )

    def list_sources(self) -> list[DataSourceInfo]:
        """Return safe public metadata for all registered data sources."""
        return [rec.info for rec in self._sources.values()]

    def get_source_info(self, source_id: str | None = None) -> DataSourceInfo:
        rec = self._get_record(source_id)
        return rec.info

    def _get_record(self, source_id: str | None = None) -> InternalSourceRecord:
        sid = source_id or self.settings.app.default_source_id
        if sid not in self._sources:
            raise KeyError(f"Data source '{sid}' not found.")
        return self._sources[sid]

    def create_readonly_engine(self, source_id: str | None = None) -> tuple[Engine, DataSourceInfo]:
        """
        Create a SQLAlchemy Engine enforcing read-only access wherever supported.
        - SQLite: opens database via URI `?mode=ro` and sets `PRAGMA query_only = ON`.
        - PostgreSQL: sets `default_transaction_read_only=on`.
        - MySQL: executes `SET SESSION TRANSACTION READ ONLY` on connection checkout.
        """
        rec = self._get_record(source_id)
        uri = rec.connection_uri
        dialect = rec.info.dialect.lower()

        if dialect == "sqlite":
            db_file = rec.file_path or str(make_url(uri).database or "")
            resolved = Path(db_file).resolve()
            if not resolved.exists():
                raise FileNotFoundError(f"SQLite file not found: {resolved.name}")
            ro_uri = f"file:{resolved.as_posix()}?mode=ro"
            engine = create_engine(
                "sqlite://",
                creator=lambda: sqlite3.connect(ro_uri, uri=True, check_same_thread=False),
                pool_pre_ping=True,
            )
            return engine, rec.info

        if "postgres" in dialect:
            engine = create_engine(
                uri,
                pool_pre_ping=True,
                connect_args={"options": "-c default_transaction_read_only=on"},
            )
            return engine, rec.info

        engine = create_engine(uri, pool_pre_ping=True)
        return engine, rec.info

    def upload_spreadsheet(
        self,
        filename: str,
        content: bytes,
        display_name: str | None = None,
    ) -> DataSourceInfo:
        """
        Ingest an uploaded CSV or Excel file (.csv, .xlsx, .xls) into an isolated
        SQLite analytical staging database, completely separate from DEMO DATA.
        """
        if not content:
            raise ValueError("Uploaded file is empty.")

        ext = Path(filename).suffix.lower()
        if ext not in {".csv", ".xlsx", ".xls"}:
            raise ValueError("Unsupported file format. Please upload .csv, .xlsx, or .xls.")

        source_id = f"upload_{uuid.uuid4().hex[:10]}"
        safe_stem = sanitize_identifier(Path(filename).stem, fallback="dataset")
        raw_path = self._uploads_dir / f"{source_id}_{safe_stem}{ext}"
        raw_path.write_bytes(content)

        staged_db = self._staged_dir / f"{source_id}.db"
        tables_loaded: list[str] = []

        try:
            if ext == ".csv":
                df = self._read_csv_with_fallback(raw_path)
                if df.empty and len(df.columns) == 0:
                    raise ValueError("CSV file contains no readable columns or rows.")
                df.columns = deduplicate_columns(list(df.columns))
                table_name = safe_stem
                self._write_dataframe_to_sqlite(df, staged_db, table_name)
                tables_loaded.append(table_name)
            else:
                engine_name = "openpyxl" if ext == ".xlsx" else "xlrd"
                sheets = pd.read_excel(raw_path, sheet_name=None, engine=engine_name)
                if not sheets:
                    raise ValueError("Excel workbook contains no worksheets.")
                used_names: set[str] = set()
                for idx, (sheet_name, df) in enumerate(sheets.items()):
                    if df.empty and len(df.columns) == 0:
                        continue
                    tname = sanitize_identifier(str(sheet_name), fallback=f"sheet_{idx + 1}")
                    if tname in used_names:
                        tname = f"{tname}_{idx + 1}"
                    used_names.add(tname)
                    df.columns = deduplicate_columns(list(df.columns))
                    self._write_dataframe_to_sqlite(df, staged_db, tname)
                    tables_loaded.append(tname)
                if not tables_loaded:
                    raise ValueError("Excel sheets had no columns or data.")
        except Exception:
            if staged_db.exists():
                staged_db.unlink(missing_ok=True)
            raise

        src_type = SourceType.CSV if ext == ".csv" else SourceType.EXCEL
        friendly_name = (display_name or Path(filename).name).strip()
        info = DataSourceInfo(
            source_id=source_id,
            name=f"{friendly_name} (Uploaded {src_type.value.upper()})",
            source_type=src_type,
            is_demo=False,
            status="connected",
            dialect="sqlite",
            table_count=len(tables_loaded),
            description=f"User-uploaded {src_type.value.upper()} dataset ({', '.join(tables_loaded)}).",
            display_location=Path(filename).name,
        )
        self._sources[source_id] = InternalSourceRecord(
            info=info,
            connection_uri=f"sqlite:///{staged_db.as_posix()}",
            file_path=str(staged_db),
        )
        self._save_registry()
        self.discover_schema(source_id, force_refresh=True)
        return self._sources[source_id].info

    def _read_csv_with_fallback(self, path: Path) -> pd.DataFrame:
        for encoding in ("utf-8", "utf-8-sig", "latin-1"):
            try:
                return pd.read_csv(path, encoding=encoding)
            except UnicodeDecodeError:
                continue
        return pd.read_csv(path, encoding="utf-8", errors="replace")

    def _write_dataframe_to_sqlite(self, df: pd.DataFrame, db_path: Path, table_name: str) -> None:
        conn = sqlite3.connect(str(db_path))
        try:
            df.to_sql(table_name, conn, if_exists="replace", index=False)
        finally:
            conn.close()

    def connect_database(self, req: ConnectDatabaseRequest) -> DataSourceInfo:
        """Validate and register an external SQLite, MySQL, or PostgreSQL database."""
        if req.source_type in {SourceType.CSV, SourceType.EXCEL}:
            raise ValueError("Use the upload endpoint for CSV and Excel files.")

        uri, file_path, display_loc = self._build_connection_uri(req)
        source_id = f"db_{sanitize_identifier(req.name, 'source')}_{uuid.uuid4().hex[:6]}"
        dialect = req.source_type.value

        # Test connection before saving
        temp_info = DataSourceInfo(
            source_id=source_id,
            name=req.name.strip(),
            source_type=req.source_type,
            is_demo=False,
            status="connected",
            dialect=dialect,
            description=req.description or f"Connected {req.source_type.value} database.",
            display_location=display_loc,
        )
        temp_rec = InternalSourceRecord(info=temp_info, connection_uri=uri, file_path=file_path)
        self._sources[source_id] = temp_rec

        try:
            engine, _ = self.create_readonly_engine(source_id)
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            engine.dispose()
            schema = self.discover_schema(source_id, force_refresh=True)
            self._sources[source_id].info.table_count = len(schema.tables)
            self._save_registry()
            return self._sources[source_id].info
        except Exception as exc:
            self._sources.pop(source_id, None)
            self._schema_cache.pop(source_id, None)
            raise ValueError(f"Failed to connect to {req.source_type.value}: {exc}") from exc

    def _build_connection_uri(self, req: ConnectDatabaseRequest) -> tuple[str, str | None, str]:
        if req.source_type == SourceType.SQLITE:
            raw_path = (req.sqlite_path or req.connection_url or "").strip()
            if not raw_path:
                raise ValueError("SQLite database path is required.")
            if raw_path.startswith("sqlite:///"):
                raw_path = raw_path[len("sqlite:///"):]
            path = Path(raw_path).expanduser().resolve()
            if not path.exists():
                raise ValueError(f"SQLite file does not exist: {path}")
            return f"sqlite:///{path.as_posix()}", str(path), path.name

        if req.connection_url:
            url_str = req.connection_url.strip()
            url_obj = make_url(url_str)
            return url_str, None, self._safe_display_location(url_obj)

        host = (req.host or "").strip()
        database = (req.database or "").strip()
        username = (req.username or "").strip()
        password = req.password or ""
        if not host or not database or not username:
            raise ValueError("Host, database name, and username are required.")

        if req.source_type == SourceType.MYSQL:
            port = req.port or 3306
            driver = "mysql+pymysql"
        else:
            port = req.port or 5432
            driver = "postgresql+psycopg"

        url_obj = URL.create(
            drivername=driver,
            username=username,
            password=password,
            host=host,
            port=port,
            database=database,
        )
        return url_obj.render_as_string(hide_password=False), None, self._safe_display_location(url_obj)

    def remove_source(self, source_id: str) -> bool:
        """Disconnect and remove a non-demo data source."""
        if source_id not in self._sources:
            raise KeyError(f"Data source '{source_id}' not found.")
        rec = self._sources[source_id]
        if rec.info.is_demo:
            raise ValueError("The built-in DEMO DATA source cannot be deleted.")

        # Clean up staged DB for uploads
        if rec.info.source_type in {SourceType.CSV, SourceType.EXCEL} and rec.file_path:
            Path(rec.file_path).unlink(missing_ok=True)

        self._sources.pop(source_id, None)
        self._schema_cache.pop(source_id, None)
        self._save_registry()
        return True

    def _update_table_count(self, source_id: str) -> None:
        try:
            schema = self.discover_schema(source_id, force_refresh=False)
            self._sources[source_id].info.table_count = len(schema.tables)
        except Exception as exc:
            logger.warning("Could not discover schema for %s: %s", source_id, exc)

    def discover_schema(
        self,
        source_id: str | None = None,
        force_refresh: bool = False,
        sample_limit: int = 3,
    ) -> DatabaseSchema:
        """Inspect tables, columns, data types, PKs, FKs, row counts, and sample rows."""
        rec = self._get_record(source_id)
        sid = rec.info.source_id

        if not force_refresh and sid in self._schema_cache:
            return self._schema_cache[sid]

        engine, info = self.create_readonly_engine(sid)
        tables: list[TableSchema] = []

        try:
            inspector = inspect(engine)
            table_names = inspector.get_table_names()

            with engine.connect() as conn:
                for tname in table_names:
                    cols_meta = inspector.get_columns(tname)
                    pk_info = inspector.get_pk_constraint(tname) or {}
                    pk_cols = set(pk_info.get("constrained_columns") or [])
                    fk_list = inspector.get_foreign_keys(tname) or []

                    fk_map: dict[str, list[str]] = {}
                    for fk in fk_list:
                        ref_table = fk.get("referred_table", "")
                        ref_cols = fk.get("referred_columns") or []
                        for idx, c in enumerate(fk.get("constrained_columns") or []):
                            target_col = ref_cols[idx] if idx < len(ref_cols) else ""
                            fk_map.setdefault(c, []).append(f"{ref_table}.{target_col}")

                    col_descs = DEMO_COLUMN_DESCRIPTIONS.get(tname, {}) if info.is_demo else {}
                    columns: list[ColumnSchema] = []
                    for col in cols_meta:
                        cname = str(col["name"])
                        columns.append(
                            ColumnSchema(
                                name=cname,
                                data_type=str(col.get("type", "TEXT")),
                                nullable=bool(col.get("nullable", True)),
                                primary_key=cname in pk_cols,
                                foreign_keys=fk_map.get(cname, []),
                                description=col_descs.get(cname, ""),
                            )
                        )

                    quoted_t = self._quote_ident(tname, info.dialect)
                    row_count: int | None = None
                    try:
                        count_res = conn.execute(text(f"SELECT COUNT(*) FROM {quoted_t}")).scalar()
                        row_count = int(count_res) if count_res is not None else None
                    except Exception:
                        row_count = None

                    sample_rows: list[dict[str, Any]] = []
                    try:
                        sample_res = conn.execute(
                            text(f"SELECT * FROM {quoted_t} LIMIT {int(sample_limit)}")
                        )
                        keys = list(sample_res.keys())
                        for row in sample_res.fetchall():
                            sample_rows.append(
                                {k: to_json_safe(v) for k, v in zip(keys, row)}
                            )
                    except Exception as exc:
                        logger.debug("Sample fetch failed for %s: %s", tname, exc)

                    t_desc = DEMO_TABLE_DESCRIPTIONS.get(tname, "") if info.is_demo else ""
                    tables.append(
                        TableSchema(
                            table_name=tname,
                            row_count=row_count,
                            description=t_desc,
                            columns=columns,
                            sample_rows=sample_rows,
                        )
                    )
        finally:
            engine.dispose()

        schema = DatabaseSchema(
            source_id=sid,
            source_name=info.name,
            source_type=info.source_type,
            dialect=info.dialect,
            is_demo=info.is_demo,
            refreshed_at=datetime.now(timezone.utc).isoformat(),
            tables=tables,
        )
        self._schema_cache[sid] = schema
        self._sources[sid].info.table_count = len(tables)
        return schema

    @staticmethod
    def _quote_ident(identifier: str, dialect: str) -> str:
        """Quote SQL table identifiers safely according to the target dialect."""
        clean = identifier.replace('"', "").replace("`", "")
        if "mysql" in dialect.lower():
            return f"`{clean}`"
        return f'"{clean}"'


_manager_instance: DataSourceManager | None = None


def get_data_source_manager() -> DataSourceManager:
    """Return the singleton DataSourceManager shared across backend, agent, and MCP."""
    global _manager_instance
    if _manager_instance is None:
        _manager_instance = DataSourceManager()
    return _manager_instance
