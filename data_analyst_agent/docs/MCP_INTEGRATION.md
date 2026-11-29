# MCP Server Integration & Testing Guide

The RiSE Data Analyst Agent exposes a standard **Model Context Protocol (MCP)** server via `mcp.server.fastmcp.FastMCP` (`app/mcp/server.py`).

## Exposed MCP Tools

1. **`ask_data(question, source_id=None, session_id="mcp_default", include_python_analysis=True)`**
   Runs the full LangGraph Data Analyst Agent and returns the grounded answer, generated SQL, validation status, retry count, preview rows, Python metrics, and chart metadata.
2. **`describe_schema(source_id=None, refresh=False)`**
   Lists available data sources and returns tables, column types, primary/foreign keys, row counts, and sample records.
3. **`run_readonly_sql(sql, source_id=None, max_rows=100)`**
   Executes strictly validated read-only `SELECT` / `WITH` queries and visibly rejects any mutation (`INSERT`, `UPDATE`, `DELETE`, `DROP`, etc.) or multi-statement SQL.

---

## 1. Running Standalone (stdio transport — default)
```bash
python -m app.mcp.server
```

## 2. Testing in MCP Inspector
With Node.js installed:
```bash
npx @modelcontextprotocol/inspector .venv/Scripts/python.exe -m app.mcp.server
```
On Linux/macOS/Docker:
```bash
npx @modelcontextprotocol/inspector python -m app.mcp.server
```
Inside MCP Inspector:
1. Click **Connect**.
2. Open **Tools** -> verify `ask_data`, `describe_schema`, and `run_readonly_sql` appear.
3. Call `describe_schema` with `{}` -> inspect the 5 demo tables.
4. Call `run_readonly_sql` with `{"sql": "SELECT COUNT(*) AS cnt FROM orders"}` -> verify `cnt: 560`.
5. Call `run_readonly_sql` with `{"sql": "DROP TABLE orders"}` -> verify security rejection error.

## 3. Connecting in Claude Desktop (`claude_desktop_config.json`)
```json
{
  "mcpServers": {
    "rise-data-analyst": {
      "command": "C:\\path\\to\\data_analyst_agent\\.venv\\Scripts\\python.exe",
      "args": ["-m", "app.mcp.server"],
      "cwd": "C:\\path\\to\\data_analyst_agent",
      "env": {
        "GROQ_API_KEY": "your_groq_api_key_here",
        "GROQ_MODEL": "openai/gpt-oss-20b"
      }
    }
  }
}
```

## 4. Running over Streamable HTTP (for Docker / Cross-Team Agents)
```bash
python -m app.mcp.server --transport streamable-http --host 0.0.0.0 --port 8001
```
Other RiSE agents (such as the Deep Research Agent or Document Intelligence Agent) can connect to `http://localhost:8001/mcp` (or `http://mcp:8001/mcp` inside Docker Compose).

## 5. Consuming Another Team's MCP Server
Set `RESEARCH_AGENT_MCP_URL` in `.env` (for example `http://localhost:8002/sse`) to allow the Data Analyst Agent to call `research_topic` when a user asks for external market or industry benchmarks. When unset, external MCP calls are safely skipped.
