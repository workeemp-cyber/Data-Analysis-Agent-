# RiSE Data Analyst Agent (Capstone Project 3)

An autonomous, production-structured **AI Data Analyst Agent** built with **Python 3.12, Streamlit, FastAPI, LangGraph, Configurable Groq LLM (`GROQ_MODEL`), ChromaDB, SQLAlchemy, Plotly, Pandas, and FastMCP**.

Users can ask natural-language analytical questions over **SQLite, PostgreSQL, MySQL, CSV, and Excel** datasets, inspect transparent agent steps, visualize results with interactive Plotly charts, maintain session-scoped follow-up memory, and export real `.csv` / `.xlsx` reports—all backed by **strict read-only SQL security** and an **isolated Python analysis sandbox**.

---

## Architecture Diagram

```mermaid
flowchart LR
    User["Student / Analyst"] --> UI["Streamlit SaaS Frontend\n(app/frontend/streamlit_app.py)"]
    UI -- "HTTP REST only" --> API["FastAPI Backend\n(app/backend/main.py)"]
    Ext["MCP Inspector / Claude Desktop /\nOther RiSE Agents"] -- "MCP (stdio / HTTP)" --> MCP["FastMCP Server\n(app/mcp/server.py)"]
    API --> Agent["LangGraph Agent\n(app/agent/graph.py)"]
    MCP --> Agent
    Agent --> RAG["ChromaDB Schema & Glossary RAG\n(app/rag/schema_index.py)"]
    Agent --> LLM["Groq LLM (Configurable GROQ_MODEL)"]
    Agent --> SQLGuard["SQLGlot AST Guard + Read-Only SQL Tool\n(app/security/sql_guard.py)"]
    Agent --> PySandbox["Isolated Python Subprocess Sandbox\n(app/security/python_sandbox.py)"]
    Agent --> Charts["Plotly Visualization Engine\n(app/analysis/charts.py)"]
    Agent --> Memory["LangGraph SqliteSaver + History Store"]
    SQLGuard --> DB["SQLite (RO) / PostgreSQL / MySQL /\nStaged CSV & Excel"]
    Agent -. "Optional" .-> Langfuse["Langfuse Tracing"]
```

---

## Key Features

- **Data Sources (`app/connectors/`):** Built-in **DEMO DATA** SQLite e-commerce database (`customers`, `products`, `orders`, `order_items`, `payments` — 560 orders, 1,098 line items), plus CSV upload, multi-sheet Excel (`.xlsx`/`.xls`) staging into isolated SQLite DBs, and SQLite / MySQL / PostgreSQL connectors with automatic schema discovery (types, PKs, FKs, row counts, sample rows).
- **Schema & Business Glossary RAG (`app/rag/`):** ChromaDB vector index over table chunks, editable business glossary (`config/glossary.yaml`), and compatible verified SQL examples (`config/verified_sql.yaml`) with hybrid cosine + lexical re-ranking so large 50+ table schemas never overflow prompts.
- **Strict Read-Only SQL Security (`app/security/sql_guard.py`, `app/tools/sql_tool.py`):** SQLGlot AST inspection + keyword safeguards block `INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `CREATE`, `TRUNCATE`, `PRAGMA`, `ATTACH`, and stacked statements, enforce timeouts and row caps (`max_rows=1000`), and open SQLite with `?mode=ro`.
- **Isolated Python Sandbox (`app/security/python_sandbox.py`):** AST allowlist + subprocess isolation with scrubbed environment variables and strict timeouts computes descriptive stats, percentages, IQR/Z-score anomalies, and linear trend forecasts from SQL output without touching the database or filesystem.
- **LangGraph Agent & Memory (`app/agent/`):** Conditional workflow routing (schema-only shortcut, bounded SQL self-correction up to `max_sql_retries`, optional Python sandbox, chart generation, grounded explanation) with `SqliteSaver` checkpoints and session-isolated history.
- **Interactive Plotly Visualizations (`app/analysis/charts.py`):** Auto-selects KPI cards, Line, Bar, Pie, Scatter, or Table and lets users switch chart types manually.
- **FastAPI & MCP Server (`app/backend/`, `app/mcp/`):** OpenAPI-documented REST API (`/health`, `/data-sources`, `/schema`, `/ask`, `/run`, `/run-sql`, `/history`, `/export`, `/glossary`) plus independently runnable FastMCP server exposing `ask_data`, `describe_schema`, and `run_readonly_sql`.
- **Streamlit SaaS UI (`app/frontend/`):** Light/Dark mode, transparent "Show Agent's Work" expanders, quick sample questions, schema & glossary editor, session resumption, and real CSV / Excel downloads. Calls FastAPI strictly over HTTP REST.

---

## Project Structure

```text
data_analyst_agent/
├── app/
│   ├── agent/          # LangGraph state, nodes, graph compiler, Groq client, history store
│   ├── analysis/       # Plotly chart auto-selection & builders
│   ├── backend/        # FastAPI REST endpoints
│   ├── connectors/     # SQLite/MySQL/Postgres/CSV/Excel connectors & Demo DB seeder
│   ├── frontend/       # Modular Streamlit SaaS UI (views/, components, API client, light/dark themes)
│   ├── mcp/            # Standalone FastMCP server & optional external MCP client
│   ├── models/         # Pydantic v2 schemas
│   ├── rag/            # ChromaDB schema, glossary, and verified SQL RAG index
│   ├── security/       # SQLGlot AST guard & isolated Python subprocess sandbox
│   ├── tools/          # Safe SQL execution & Python Pandas analysis tools
│   └── utils/          # Config loader, shared helpers, secret-redacting logger, Langfuse tracing, CSV/Excel exporters
├── config/
│   ├── config.yaml
│   ├── glossary.yaml
│   ├── verified_sql.yaml
│   └── prompts/system_prompts.yaml
├── data/
│   ├── demo/           # Auto-seeded demo_ecommerce.db (DEMO DATA)
│   └── uploads/        # User-uploaded spreadsheets & isolated staged SQLite DBs
├── docs/               # SDD SPEC, LLD, MCP Guide, Test Sheet, Evaluation Report
├── scripts/            # Demo DB generator
├── tests/              # Pytest unit, security, API, MCP, and 28-case evaluation suite
├── .env.example
├── Dockerfile
├── docker-compose.yml
├── pyproject.toml
├── requirements.txt
└── run.py
```

---

## Quick Start (Local — Windows / macOS / Linux)

### 1. Create Virtual Environment (Python 3.12) & Install Dependencies
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
*(Linux/macOS: `python3.12 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt`)*

### 2. Configure Environment Variables
```powershell
copy .env.example .env
```
Edit `.env` and add your Groq API key (and optionally change `GROQ_MODEL`):
```env
GROQ_API_KEY=your_groq_api_key_here
GROQ_MODEL=openai/gpt-oss-20b
```
*(If `GROQ_API_KEY` is omitted, the app starts normally for schema browsing, uploads, and direct read-only SQL, and reports a clear error if you run an AI question.)*

### 3. Seed Demo Data & Run the Full App (FastAPI + Streamlit)
```powershell
python scripts/seed_demo_db.py
python run.py
```
- **Streamlit UI:** `http://127.0.0.1:8501`
- **FastAPI Swagger / OpenAPI Docs:** `http://127.0.0.1:8000/docs`

### 4. Run Standalone MCP Server
```powershell
python -m app.mcp.server
# Or over Streamable HTTP:
python -m app.mcp.server --transport streamable-http --host 127.0.0.1 --port 8001
```
See [docs/MCP_INTEGRATION.md](docs/MCP_INTEGRATION.md) for MCP Inspector and Claude Desktop setup.

---

## Docker Deployment
```bash
cp .env.example .env   # add GROQ_API_KEY in .env
docker compose up --build
```
Services started:
- `backend` (`http://localhost:8000`)
- `frontend` (`http://localhost:8501`)
- `mcp` (`http://localhost:8001`)

---

## Testing & Evaluation (One Command)
```powershell
.\.venv\Scripts\python.exe -m pytest --cov=app --cov-report=term-missing
```
**Observed Test Results (Verified):**
- **73 / 73 tests passed** across SQL security, connectors, ChromaDB RAG (including 50+ table scale test), Python sandbox security & timeouts, Plotly chart selection, FastAPI endpoints, CSV/Excel exports, MCP tools, and **28 benchmark evaluation cases**.
- See [docs/EVALUATION_REPORT.md](docs/EVALUATION_REPORT.md) and [docs/TEST_CASES.md](docs/TEST_CASES.md) for details.

---

## 20+ Sample Demo Questions
1. What is our total revenue?
2. Which 5 products generated the most revenue?
3. What is our average order value?
4. Which month had the highest revenue?
5. How many customers placed orders this month?
6. Which customers have not ordered in the last 90 days?
7. Which product category has the highest sales?
8. Show monthly revenue for the last 12 months.
9. Compare sales across categories.
10. Identify potential revenue anomalies.
11. What is the distribution of orders by status?
12. Which payment methods are most popular by total payment amount?
13. Who are our top 10 customers by lifetime spend?
14. Show the revenue breakdown by customer segment.
15. What percentage of orders were cancelled?
16. Which city generates the most revenue?
17. Compare average order value across customer segments.
18. Show daily order volume and revenue trend for the last 30 days.
19. Which products have the highest average quantity per order?
20. How many repeat customers do we have vs one-time buyers?
21. What is the relationship between product price and total units sold?
22. Forecast the next 3 months of revenue based on the historical monthly trend.

---

## Known Limitations
- **Live LLM Evaluation Requires `GROQ_API_KEY`:** Automated CI tests verify the complete LangGraph pipeline using a deterministic test model double (`DeterministicTestLLM`); live Groq inference requires setting `GROQ_API_KEY` in `.env`.
- **External MySQL / PostgreSQL & Docker Runtime:** MySQL/PostgreSQL connectors and `docker compose up` require external database servers or a running Docker daemon to connect live; `docker compose config` syntax has been verified.
- **Python Sandbox Isolation:** Uses AST validation + isolated subprocess execution with stripped environment variables and timeouts by default (portable across Windows/Linux/Docker without requiring nested Docker-in-Docker).
- **Forecasting Scope:** Built-in fallback forecasting uses linear trend projection (`numpy.polyfit`), suitable for short-horizon directional estimates rather than seasonal ARIMA modeling.
