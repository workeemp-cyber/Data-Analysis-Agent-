"""
Centralized configuration loader for the RiSE Data Analyst Agent.

Loads environment variables from `.env` and structured application settings
from `config/config.yaml`, `config/glossary.yaml`, `config/verified_sql.yaml`,
and `config/prompts/system_prompts.yaml`.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field


PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env", override=False)


def mask_secret(value: str | None) -> str:
    """Return a masked representation of a secret so credentials never leak in UI or logs."""
    if not value:
        return "Not configured"
    cleaned = value.strip()
    if len(cleaned) <= 8:
        return "*" * len(cleaned)
    return f"{cleaned[:4]}...{cleaned[-4:]}"


def _load_yaml(path: Path) -> dict[str, Any]:
    """Load a YAML file safely, returning an empty dict if missing."""
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        return {}
    return data


class AppMetaConfig(BaseModel):
    """Top-level application identity and default data source settings."""

    name: str = "RiSE Data Analyst Agent"
    version: str = "1.0.0"
    description: str = ""
    default_source_id: str = "demo_ecommerce"


class LLMConfig(BaseModel):
    """Default LLM provider and generation settings from config.yaml."""

    provider: str = "groq"
    default_model: str = "openai/gpt-oss-20b"
    temperature: float = 0.0
    max_tokens: int = 2048
    request_timeout_seconds: int = 45


class AgentConfig(BaseModel):
    """Execution bounds preventing infinite agent loops or hung tool calls."""

    max_steps: int = 12
    max_sql_retries: int = 3
    tool_timeout_seconds: int = 15


class SQLSecurityConfig(BaseModel):
    """Read-only SQL guardrail defaults, row cap, and timeout settings."""

    max_rows: int = 1000
    query_timeout_seconds: int = 10
    allow_multiple_statements: bool = False
    allowed_statements: list[str] = Field(default_factory=lambda: ["SELECT", "WITH"])
    blocked_keywords: list[str] = Field(
        default_factory=lambda: [
            "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE",
            "TRUNCATE", "REPLACE", "ATTACH", "DETACH", "PRAGMA",
            "GRANT", "REVOKE", "EXEC", "EXECUTE", "MERGE", "CALL", "VACUUM",
        ]
    )


class PythonSandboxConfig(BaseModel):
    """Subprocess limits and safe module allowlist for Python/Pandas analysis."""

    timeout_seconds: int = 10
    max_memory_mb: int = 256
    max_output_chars: int = 12000
    allowed_imports: list[str] = Field(
        default_factory=lambda: [
            "pandas", "numpy", "math", "statistics",
            "datetime", "json", "re", "collections",
        ]
    )


class RAGConfig(BaseModel):
    """ChromaDB persistence directory and top-K retrieval budgets."""

    persist_directory: str = "data/chroma"
    collection_prefix: str = "rise_analyst"
    top_k_tables: int = 6
    top_k_glossary: int = 5
    top_k_examples: int = 4


class StorageConfig(BaseModel):
    """Filesystem locations for SQLite demo data, uploads, checkpoints, and history."""

    demo_db_path: str = "data/demo/demo_ecommerce.db"
    uploads_dir: str = "data/uploads"
    staged_dbs_dir: str = "data/uploads/staged_dbs"
    checkpoint_db_path: str = "data/checkpoints.db"
    history_db_path: str = "data/history.db"
    registry_path: str = "data/datasources.json"


class Settings(BaseModel):
    """Combined runtime configuration merging YAML defaults with `.env` overrides."""

    project_root: Path = PROJECT_ROOT
    app: AppMetaConfig = Field(default_factory=AppMetaConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    agent: AgentConfig = Field(default_factory=AgentConfig)
    sql_security: SQLSecurityConfig = Field(default_factory=SQLSecurityConfig)
    python_sandbox: PythonSandboxConfig = Field(default_factory=PythonSandboxConfig)
    rag: RAGConfig = Field(default_factory=RAGConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    sample_questions: list[str] = Field(default_factory=list)

    # Runtime environment variables
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-20b"
    llm_temperature: float = 0.0
    database_url: str = ""
    backend_host: str = "127.0.0.1"
    backend_port: int = 8000
    api_base_url: str = "http://127.0.0.1:8000"
    streamlit_port: int = 8501
    langfuse_secret_key: str = ""
    langfuse_public_key: str = ""
    langfuse_host: str = "http://localhost:3000"
    research_agent_mcp_url: str = ""

    def resolve_path(self, relative_or_abs: str) -> Path:
        """Resolve a configured relative path against the project root."""
        p = Path(relative_or_abs)
        return p if p.is_absolute() else (self.project_root / p).resolve()

    @property
    def is_groq_configured(self) -> bool:
        return bool(self.groq_api_key)

    @property
    def is_langfuse_configured(self) -> bool:
        return bool(self.langfuse_secret_key and self.langfuse_public_key)


def load_settings(config_path: Path | None = None) -> Settings:
    """Load fresh Settings from YAML config and current environment variables."""
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    cfg_file = config_path or (PROJECT_ROOT / "config" / "config.yaml")
    raw = _load_yaml(cfg_file)

    llm_raw = raw.get("llm", {})
    default_model = llm_raw.get("default_model", "openai/gpt-oss-20b")
    default_temp = float(llm_raw.get("temperature", 0.0))

    groq_model = os.getenv("GROQ_MODEL", "").strip() or default_model
    temp_env = os.getenv("LLM_TEMPERATURE", "").strip()
    temperature = float(temp_env) if temp_env else default_temp

    return Settings(
        project_root=PROJECT_ROOT,
        app=AppMetaConfig(**raw.get("app", {})),
        llm=LLMConfig(**llm_raw),
        agent=AgentConfig(**raw.get("agent", {})),
        sql_security=SQLSecurityConfig(**raw.get("sql_security", {})),
        python_sandbox=PythonSandboxConfig(**raw.get("python_sandbox", {})),
        rag=RAGConfig(**raw.get("rag", {})),
        storage=StorageConfig(**raw.get("storage", {})),
        sample_questions=list(raw.get("sample_questions", [])),
        groq_api_key=os.getenv("GROQ_API_KEY", "").strip(),
        groq_model=groq_model,
        llm_temperature=temperature,
        database_url=os.getenv("DATABASE_URL", "").strip(),
        backend_host=os.getenv("BACKEND_HOST", "127.0.0.1").strip(),
        backend_port=int(os.getenv("BACKEND_PORT", "8000")),
        api_base_url=os.getenv("API_BASE_URL", "http://127.0.0.1:8000").strip(),
        streamlit_port=int(os.getenv("STREAMLIT_PORT", "8501")),
        langfuse_secret_key=os.getenv("LANGFUSE_SECRET_KEY", "").strip(),
        langfuse_public_key=os.getenv("LANGFUSE_PUBLIC_KEY", "").strip(),
        langfuse_host=os.getenv("LANGFUSE_HOST", "http://localhost:3000").strip(),
        research_agent_mcp_url=os.getenv("RESEARCH_AGENT_MCP_URL", "").strip(),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance (call clear_settings_cache to reload)."""
    return load_settings()


def clear_settings_cache() -> None:
    """Invalidate cached settings after config or env changes."""
    get_settings.cache_clear()


def load_prompts() -> dict[str, str]:
    """Load prompt templates from config/prompts/system_prompts.yaml."""
    raw = _load_yaml(PROJECT_ROOT / "config" / "prompts" / "system_prompts.yaml")
    return {str(k): str(v) for k, v in raw.items()}


def load_glossary() -> list[dict[str, Any]]:
    """Load business glossary definitions from config/glossary.yaml."""
    raw = _load_yaml(PROJECT_ROOT / "config" / "glossary.yaml")
    terms = raw.get("terms", [])
    return terms if isinstance(terms, list) else []


def save_glossary(terms: list[dict[str, Any]]) -> None:
    """Persist updated business glossary terms to config/glossary.yaml."""
    path = PROJECT_ROOT / "config" / "glossary.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        yaml.safe_dump({"terms": terms}, handle, sort_keys=False, allow_unicode=True)


def load_verified_examples() -> list[dict[str, Any]]:
    """Load verified question-to-SQL examples from config/verified_sql.yaml."""
    raw = _load_yaml(PROJECT_ROOT / "config" / "verified_sql.yaml")
    examples = raw.get("examples", [])
    return examples if isinstance(examples, list) else []
