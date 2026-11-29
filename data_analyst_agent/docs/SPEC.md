# Specification (SDD) — RiSE Data Analyst Agent (Capstone Project 3)

## 1. Problem Statement
Traditional text-to-SQL prototypes convert a single question into a single fragile SQL query without inspecting schemas, enforcing read-only safety, repairing syntax/column errors, running statistical follow-up analysis, or keeping conversational context. Business users and analysts need an autonomous, transparent agent that discovers schemas across databases and spreadsheets, retrieves relevant business definitions, writes and verifies read-only SQL, runs isolated Python/Pandas analytics, builds interactive charts, and explains results in plain English.

## 2. Target Users
- **Business & Operations Analysts:** Ask natural-language questions over sales, customer, and spreadsheet datasets without writing complex joins.
- **Engineering & Product Teams:** Embed the agent cleanly via REST (`POST /run`, `POST /ask`) or Model Context Protocol (`ask_data`, `describe_schema`, `run_readonly_sql`).
- **RiSE Reviewers & Mentors:** Inspect spec compliance, test coverage, architecture separation, guardrails, and observability.

## 3. User Stories & Acceptance Criteria

| ID | User Story | Acceptance Criteria |
|---|---|---|
| US-01 | As a user, I can query a ready-to-use demo SQLite DB immediately | Built-in `demo_ecommerce.db` auto-populates with 5 tables (`customers`, `products`, `orders`, `order_items`, `payments`) clearly marked `DEMO DATA`. |
| US-02 | As a user, I can upload CSV/Excel files or connect SQLite/MySQL/PostgreSQL | Files stage into isolated SQLite DBs without mixing with Demo Data; external connections validate connectivity and never leak passwords. |
| US-03 | As a user, the agent selects only relevant tables & glossary rules | ChromaDB RAG retrieves top-K tables, business glossary rules (`glossary.yaml`), and compatible verified SQL examples (`verified_sql.yaml`). |
| US-04 | As a security owner, no write or multi-statement SQL can execute | SQLGlot AST guard + driver-level read-only modes reject `INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `CREATE`, `TRUNCATE`, `PRAGMA`, stacked queries, and enforce row limits & timeouts. |
| US-05 | As a user, SQL failures trigger bounded self-correction | Agent catches SQL execution errors and retries up to `max_sql_retries` (default 3) without infinite loops. |
| US-06 | As an analyst, Python statistics/anomalies/forecasts run safely | Pandas/NumPy code executes inside an isolated subprocess sandbox with AST allowlist, stripped env secrets, and timeout enforcement. |
| US-07 | As a user, I can ask follow-up questions and export real results | LangGraph `SqliteSaver` + session history isolate users by `session_id`; CSV and Excel exports download real query/analysis output. |
| US-08 | As another team/agent, I can call this agent via REST or MCP | FastAPI exposes typed Pydantic endpoints (`/run`, `/ask`, `/run-sql`, `/schema`); FastMCP exposes `ask_data`, `describe_schema`, `run_readonly_sql`. |

## 4. Scope & Out-of-Scope
- **In Scope:** Read-only SQL across SQLite/MySQL/PostgreSQL, CSV/Excel staging, ChromaDB schema/glossary RAG, LangGraph stateful orchestration with bounded retries, isolated Python subprocess sandbox, Plotly visualization with manual switching, Streamlit SaaS UI (REST-only separation), FastAPI backend, FastMCP server, optional Langfuse tracing, Docker Compose, 25+ evaluation test cases.
- **Out of Scope:** Write/ETL database mutations (`INSERT`/`UPDATE`/`DELETE`), multi-user OAuth RBAC login, distributed Spark clusters.

## 5. Success Metrics
- 0 write operations permitted against any connected database.
- >= 70% unit/integration code coverage across core modules.
- >= 25 automated evaluation cases covering aggregation, joins, dates, retries, unsafe inputs, follow-ups, Python analytics, and chart selection.
- Sub-15 ms ChromaDB schema retrieval latency on 50+ table schemas.
