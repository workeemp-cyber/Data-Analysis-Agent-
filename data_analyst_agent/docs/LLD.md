# Low-Level Design (LLD) — RiSE Data Analyst Agent

## 1. System Architecture Diagram

```mermaid
flowchart LR
    User["User / Browser"] --> UI["Streamlit SaaS Frontend\n(app/frontend/streamlit_app.py)"]
    UI -- "HTTP REST only (httpx)" --> API["FastAPI Backend\n(app/backend/main.py)"]
    ExtAgent["Other Team Agent /\nClaude Desktop / MCP Inspector"] -- "MCP (stdio / HTTP)" --> MCP["FastMCP Server\n(app/mcp/server.py)"]
    API --> Agent["LangGraph Analyst Agent\n(app/agent/graph.py)"]
    MCP --> Agent
    Agent --> RAG["ChromaDB Schema & Glossary RAG\n(app/rag/schema_index.py)"]
    Agent --> LLM["Configurable Groq LLM\n(GROQ_MODEL env)"]
    Agent --> SQLTool["Read-Only SQL Tool + SQLGlot Guard\n(app/tools/sql_tool.py)"]
    Agent --> PySandbox["Isolated Python Subprocess Sandbox\n(app/security/python_sandbox.py)"]
    Agent --> Charts["Plotly Chart Selector\n(app/analysis/charts.py)"]
    Agent --> Memory["SqliteSaver Checkpoints +\nSession History Store"]
    SQLTool --> Connectors["DataSourceManager\n(SQLite RO / MySQL / PostgreSQL / CSV & Excel Staged)"]
    Agent -. "Optional" .-> Langfuse["Langfuse Tracing"]
    Agent -. "Optional MCP" .-> ResearchMCP["Research Agent MCP"]
```

## 2. LangGraph Agent State Graph

```mermaid
stateDiagram-v2
    [*] --> understand_question
    understand_question --> explain_result : unsafe / injection / missing API key
    understand_question --> retrieve_schema : valid question
    retrieve_schema --> select_schema
    select_schema --> explain_result : schema_question
    select_schema --> generate_sql : analytical query
    generate_sql --> validate_and_execute_sql
    validate_and_execute_sql --> correct_sql : sql_error & retries < max_sql_retries
    correct_sql --> validate_and_execute_sql
    validate_and_execute_sql --> explain_result : fatal sql_error or 0 rows
    validate_and_execute_sql --> analyze_python : needs_python == true
    validate_and_execute_sql --> generate_chart : needs_python == false & needs_chart
    analyze_python --> generate_chart : needs_chart
    analyze_python --> explain_result : table/no chart
    generate_chart --> explain_result
    explain_result --> [*]
```

## 3. Module Breakdown

| Module | Path | Responsibility |
|---|---|---|
| Config & Secrets | `app/utils/config.py`, `logging.py`, `helpers.py` | Loads `.env` + YAML configs, shared helpers, masks secrets in UI & logs. |
| Connectors & Discovery | `app/connectors/manager.py`, `demo_data.py` | Manages SQLite/MySQL/Postgres connections, stages CSV/Excel uploads, discovers PK/FK/types/samples. |
| Schema & Glossary RAG | `app/rag/schema_index.py` | Deterministic 384-d embeddings in ChromaDB + lexical re-ranking over tables, glossary, and verified SQL. |
| SQL Guard & Execution | `app/security/sql_guard.py`, `app/tools/sql_tool.py` | SQLGlot AST inspection + blocked keyword scan + read-only engine + timeout + row cap. |
| Python Sandbox | `app/security/python_sandbox.py`, `sandbox_worker.py`, `app/tools/python_tool.py` | AST allowlist + isolated subprocess with scrubbed env vars & timeout. |
| Visualization | `app/analysis/charts.py` | Auto-selects KPI, Line, Bar, Pie, Scatter, or Table and builds Plotly figure JSON. |
| LangGraph Agent | `app/agent/state.py`, `nodes.py`, `graph.py`, `history_store.py`, `llm_client.py` | Stateful orchestration, bounded SQL retries, SqliteSaver memory, Groq integration. |
| FastAPI Service | `app/backend/main.py` | OpenAPI-documented REST interface consumed by Streamlit and external clients. |
| MCP Server & Client | `app/mcp/server.py`, `app/mcp/client.py` | Exposes `ask_data`, `describe_schema`, `run_readonly_sql`; optional external MCP client. |
| Streamlit Frontend | `app/frontend/streamlit_app.py`, `components.py`, `views/`, `api_client.py`, `theme.py` | Modular SaaS UI calling FastAPI strictly over HTTP REST; light/dark modes, exports, work transparency. |

## 4. FastAPI Endpoints

- `GET /health` -> `HealthResponse`
- `GET /settings` -> Sanitized runtime config (masked secrets)
- `GET /data-sources` -> `list[DataSourceInfo]`
- `POST /data-sources/upload` -> Multipart CSV / `.xlsx` / `.xls` upload
- `POST /data-sources/connect` -> `ConnectDatabaseRequest` -> `DataSourceInfo`
- `DELETE /data-sources/{source_id}` -> Remove non-demo data source
- `GET /schema?source_id=&refresh=` -> `DatabaseSchema`
- `POST /ask` & `POST /run` -> `AskRequest` -> `AskResponse`
- `POST /run-sql` -> `RunSQLRequest` -> `SQLExecutionResult`
- `GET /history`, `GET /history/sessions`, `DELETE /history/{session_id}`
- `POST /charts/render` -> `ChartRenderRequest` -> `ChartSpec`
- `POST /export` -> `ExportRequest` -> CSV or `.xlsx` `StreamingResponse`
- `GET /glossary`, `PUT /glossary` -> Read/edit `config/glossary.yaml` and re-index ChromaDB

## 5. MCP Tool Definitions

1. `ask_data(question: str, source_id: str | None = None, session_id: str = "mcp_default", include_python_analysis: bool = True) -> dict`
2. `describe_schema(source_id: str | None = None, refresh: bool = False) -> dict`
3. `run_readonly_sql(sql: str, source_id: str | None = None, max_rows: int = 100) -> dict`

## 6. RAG Design
- **Chunking:** One cohesive table chunk per table containing table name, row count, description, column names/types/PK/FK/descriptions, and 2 sanitized sample rows; one chunk per glossary term; one chunk per verified SQL example.
- **Embeddings:** Local deterministic 384-d L2-normalized semantic feature-hashing (`LocalSemanticEmbeddingFunction`) splitting `snake_case`, `camelCase`, bigrams, and trigrams for zero-network reliability.
- **Vector Store:** ChromaDB `PersistentClient` (`data/chroma/`) with cosine HNSW distance.
- **Retrieval & Re-ranking:** Hybrid score `0.65 * cosine_similarity + 0.35 * lexical_overlap` plus automatic FK neighbor table inclusion and schema compatibility filtering for verified SQL examples.

## 7. Error Handling, Bounded Retries & Targets
- **Max SQL Retries:** `3` (`config.yaml: agent.max_sql_retries`) — security-rejected queries do not retry.
- **Max Agent Steps:** `12` (`agent.max_steps`).
- **SQL Timeout:** `10s` (`sql_security.query_timeout_seconds`), SQLite `set_progress_handler` abort.
- **Python Sandbox Timeout:** `10s` (`python_sandbox.timeout_seconds`) subprocess hard kill.
- **Row Cap:** `1000` rows max (`sql_security.max_rows`).
- **Latency Target:** < 50ms local tool execution; 1-4s end-to-end with Groq inference.
