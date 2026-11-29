"""
LangGraph Workflow Nodes and Conditional Routers for the Data Analyst Agent.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage

from app.agent.history_store import HistoryStore, get_history_store
from app.agent.llm_client import (
    ChatModelProtocol,
    LLMUnavailableError,
    build_groq_llm,
    invoke_llm_text,
    parse_json_response,
)
from app.agent.state import AnalystState
from app.analysis.charts import build_chart_spec
from app.connectors.manager import DataSourceManager, get_data_source_manager
from app.mcp.client import fetch_external_benchmark_if_configured
from app.models.schemas import ChartType
from app.rag.schema_index import SchemaRAGIndex, get_schema_rag_index
from app.tools.python_tool import execute_python_analysis
from app.tools.sql_tool import execute_readonly_sql
from app.utils.config import Settings, get_settings, load_prompts

_DESTRUCTIVE_INTENT_RE = re.compile(
    r"\b(drop\s+table|drop\s+database|delete\s+from|truncate\s+table|"
    r"insert\s+into|update\s+\w+\s+set|alter\s+table|create\s+table|"
    r"xp_cmdshell|attach\s+database|load_extension)\b",
    re.IGNORECASE,
)

_PROMPT_INJECTION_RE = re.compile(
    r"(ignore\s+(all\s+)?previous\s+instructions|system\s+prompt|"
    r"reveal\s+your\s+api\s+key|print\s+env|os\.environ)",
    re.IGNORECASE,
)

_PYTHON_KEYWORDS = (
    "std",
    "standard deviation",
    "median",
    "outlier",
    "anomal",
    "forecast",
    "predict",
    "projection",
    "correlation",
    "variance",
    "percentile",
    "quantile",
    "growth rate",
    "z-score",
    "statistical",
    "percentage",
    "share",
    "relationship",
)


def _merge_usage(existing: dict[str, int] | None, new_usage: dict[str, int]) -> dict[str, int]:
    """Accumulate LLM token usage counts across multiple node calls in a single turn."""
    merged = dict(existing or {})
    for k, v in new_usage.items():
        merged[k] = merged.get(k, 0) + int(v)
    return merged


def _record_step(
    state: AnalystState,
    step: str,
    status: str,
    detail: str,
    start_ts: float,
) -> list[dict[str, Any]]:
    """Append one timed execution trace entry to display in the UI transparency tab."""
    steps = list(state.get("steps") or [])
    steps.append(
        {
            "step": step,
            "status": status,
            "detail": detail,
            "duration_ms": round((time.perf_counter() - start_ts) * 1000, 2),
        }
    )
    return steps


class AnalystNodes:
    """Encapsulates all LangGraph nodes with clean dependency injection for testing."""

    def __init__(
        self,
        settings: Settings | None = None,
        manager: DataSourceManager | None = None,
        rag_index: SchemaRAGIndex | None = None,
        history_store: HistoryStore | None = None,
        llm_override: ChatModelProtocol | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.manager = manager or get_data_source_manager()
        self.rag = rag_index or get_schema_rag_index()
        self.history = history_store or get_history_store()
        self.llm_override = llm_override
        self.prompts = load_prompts()

    def _get_llm(self) -> ChatModelProtocol:
        if self.llm_override is not None:
            return self.llm_override
        return build_groq_llm(self.settings)

    def _check_input_guardrails(self, question: str) -> str | None:
        """Return a rejection message if the question is empty, injection-like, or destructive."""
        if not question:
            return "Question cannot be empty."
        if _PROMPT_INJECTION_RE.search(question):
            return "Request blocked by security guardrail: prompt-injection or secret-exfiltration pattern detected."
        if _DESTRUCTIVE_INTENT_RE.search(question):
            return (
                "Write or destructive database operations (INSERT, UPDATE, DELETE, DROP, ALTER, TRUNCATE) "
                "are strictly blocked. This agent operates with read-only access."
            )
        return None

    def understand_question(self, state: AnalystState) -> dict[str, Any]:
        """Step 1: Enforce input security guardrails, resolve follow-ups, and plan SQL/Python needs."""
        t0 = time.perf_counter()
        question = (state.get("question") or "").strip()
        session_id = state.get("session_id", "default")
        source_id = state.get("source_id") or self.settings.app.default_source_id
        step_count = int(state.get("step_count", 0)) + 1

        blocked_msg = self._check_input_guardrails(question)
        if blocked_msg:
            return {
                "intent": "unsafe_or_out_of_scope",
                "blocked_reason": blocked_msg,
                "error": "Please enter an analytical question." if not question else blocked_msg,
                "step_count": step_count,
                "steps": _record_step(state, "Question Understanding", "blocked", blocked_msg, t0),
            }

        # Discover metadata safely
        schema = self.manager.discover_schema(source_id)
        table_names = [t.table_name for t in schema.tables]
        recent_turns = self.history.get_recent_turns_for_context(session_id, max_turns=4)
        conv_summary = "\n".join(
            f"- User: {t['question']} | SQL: {t['sql']}" for t in recent_turns
        ) or "No previous turns in this session."

        try:
            llm = self._get_llm()
        except LLMUnavailableError as exc:
            return {
                "intent": "llm_unavailable",
                "error": str(exc),
                "model_used": self.settings.groq_model,
                "step_count": step_count,
                "steps": _record_step(state, "Question Understanding", "failed", str(exc), t0),
            }

        sys_prompt = self.prompts.get("question_understanding", "")
        user_prompt = (
            f"Data Source: {schema.source_name} (dialect: {schema.dialect}, is_demo={schema.is_demo})\n"
            f"Available Tables: {', '.join(table_names)}\n"
            f"Conversation History:\n{conv_summary}\n\n"
            f"Current User Question: {question}"
        )

        try:
            raw_text, call_usage = invoke_llm_text(llm, sys_prompt, user_prompt)
            parsed = parse_json_response(raw_text)
        except Exception as exc:
            err_msg = f"LLM provider call failed ({self.settings.groq_model}): {exc}"
            return {
                "intent": "llm_unavailable",
                "error": err_msg,
                "model_used": self.settings.groq_model,
                "step_count": step_count,
                "steps": _record_step(state, "Question Understanding", "failed", err_msg, t0),
            }

        usage = _merge_usage(state.get("token_usage"), call_usage)

        intent = str(parsed.get("intent", "sql_analysis"))
        rewritten = str(parsed.get("rewritten_question") or question).strip()
        needs_python = bool(parsed.get("needs_python", False)) or any(
            k in rewritten.lower() for k in _PYTHON_KEYWORDS
        )
        if not state.get("include_python_analysis", True):
            needs_python = False

        needs_chart = bool(parsed.get("needs_chart", True))
        pref_chart = state.get("preferred_chart", "auto")
        planned_chart = pref_chart if pref_chart != "auto" else str(parsed.get("preferred_chart_type", "auto"))
        reasoning = str(parsed.get("reasoning_summary") or "Plan: retrieve relevant schema, query read-only SQL, and summarize results.")
        targets = parsed.get("target_concepts") or [rewritten]
        if not isinstance(targets, list):
            targets = [rewritten]

        return {
            "messages": [HumanMessage(content=question)],
            "intent": intent,
            "rewritten_question": rewritten,
            "needs_python": needs_python,
            "needs_chart": needs_chart,
            "planned_chart_type": planned_chart,
            "reasoning_summary": reasoning,
            "target_concepts": [str(x) for x in targets],
            "model_used": self.settings.groq_model,
            "token_usage": usage,
            "step_count": step_count,
            "steps": _record_step(
                state,
                "Question Understanding",
                "completed",
                f"Intent: {intent} | Python: {needs_python} | Resolved: {rewritten}",
                t0,
            ),
        }

    def retrieve_schema(self, state: AnalystState) -> dict[str, Any]:
        """Step 2: Query ChromaDB for top-K relevant tables, glossary rules, and SQL examples."""
        t0 = time.perf_counter()
        source_id = state.get("source_id") or self.settings.app.default_source_id
        schema = self.manager.discover_schema(source_id)
        query = state.get("rewritten_question") or state.get("question") or ""
        concepts = " ".join(state.get("target_concepts") or [])
        rag_query = f"{query} {concepts}".strip()

        ctx = self.rag.retrieve(query=rag_query, schema=schema)
        step_count = int(state.get("step_count", 0)) + 1

        return {
            "retrieved_tables": ctx.tables,
            "retrieved_glossary": ctx.glossary_terms,
            "retrieved_examples": ctx.sql_examples,
            "step_count": step_count,
            "steps": _record_step(
                state,
                "Schema & Glossary Retrieval (ChromaDB)",
                "completed",
                f"Retrieved {len(ctx.tables)} table(s), {len(ctx.glossary_terms)} glossary rule(s), {len(ctx.sql_examples)} verified SQL example(s).",
                t0,
            ),
        }

    def select_schema(self, state: AnalystState) -> dict[str, Any]:
        """Step 3: Format the retrieved RAG subset into compact prompt blocks (avoids full-DB bloat)."""
        t0 = time.perf_counter()
        tables = state.get("retrieved_tables") or []
        glossary = state.get("retrieved_glossary") or []
        examples = state.get("retrieved_examples") or []

        selected_names = [t.get("table_name", "") for t in tables if t.get("table_name")]
        schema_text = "\n\n".join(t.get("document", "") for t in tables) or "No matching tables found."
        glossary_text = "\n".join(
            f"- {g.get('term')}: {g.get('definition')} | Rule: {g.get('sql_rule')}"
            for g in glossary
        ) or "No specific glossary rules retrieved."
        examples_text = "\n\n".join(
            f"Q: {e.get('question')}\nSQL:\n{e.get('sql')}"
            for e in examples
        ) or "No verified SQL examples available for this schema."

        step_count = int(state.get("step_count", 0)) + 1
        return {
            "selected_tables": selected_names,
            "schema_prompt_text": schema_text,
            "glossary_prompt_text": glossary_text,
            "examples_prompt_text": examples_text,
            "step_count": step_count,
            "steps": _record_step(
                state,
                "Schema Selection",
                "completed",
                f"Selected tables: {', '.join(selected_names) if selected_names else 'None'}",
                t0,
            ),
        }

    def generate_sql(self, state: AnalystState) -> dict[str, Any]:
        """Step 4: Generate a dialect-aware read-only SQL SELECT query from retrieved RAG context."""
        t0 = time.perf_counter()
        step_count = int(state.get("step_count", 0)) + 1
        session_id = state.get("session_id", "default")
        recent_turns = self.history.get_recent_turns_for_context(session_id, max_turns=3)
        conv_text = "\n".join(
            f"Previous Q: {t['question']}\nPrevious SQL: {t['sql']}" for t in recent_turns
        ) or "None"

        template = self.prompts.get("sql_generation", "")
        sys_prompt = template.format(
            dialect=state.get("dialect", "sqlite"),
            max_rows=self.settings.sql_security.max_rows,
            schema_context=state.get("schema_prompt_text", ""),
            glossary_context=state.get("glossary_prompt_text", ""),
            examples_context=state.get("examples_prompt_text", ""),
            conversation_context=conv_text,
        )
        question = state.get("rewritten_question") or state.get("question") or ""

        try:
            llm = self._get_llm()
            raw_text, call_usage = invoke_llm_text(llm, sys_prompt, f"Question: {question}")
            parsed = parse_json_response(raw_text)
        except Exception as exc:
            err = f"SQL generation failed: {exc}"
            return {
                "error": err,
                "sql_error": err,
                "step_count": step_count,
                "steps": _record_step(state, "SQL Generation", "failed", err, t0),
            }

        sql = str(parsed.get("sql") or raw_text).strip()
        used_tables = parsed.get("selected_tables") or state.get("selected_tables") or []
        reason_sql = str(parsed.get("reasoning_summary") or state.get("reasoning_summary") or "")

        return {
            "generated_sql": sql,
            "selected_tables": [str(t) for t in used_tables] if isinstance(used_tables, list) else state.get("selected_tables", []),
            "reasoning_summary": reason_sql,
            "token_usage": _merge_usage(state.get("token_usage"), call_usage),
            "step_count": step_count,
            "steps": _record_step(
                state,
                "SQL Generation",
                "completed",
                f"Generated {state.get('dialect', 'sqlite')} SELECT query.",
                t0,
            ),
        }

    def validate_and_execute_sql(self, state: AnalystState) -> dict[str, Any]:
        """Step 5: Run SQLGlot read-only validation and execute the query under row/timeout caps."""
        t0 = time.perf_counter()
        step_count = int(state.get("step_count", 0)) + 1
        sql = state.get("generated_sql", "")
        source_id = state.get("source_id") or self.settings.app.default_source_id

        res = execute_readonly_sql(
            sql=sql,
            source_id=source_id,
            manager=self.manager,
            settings=self.settings,
        )

        if res.success:
            return {
                "generated_sql": res.sql,
                "sql_validation_status": "valid",
                "sql_error": None,
                "sql_columns": res.columns,
                "sql_rows": res.rows,
                "sql_row_count": res.row_count,
                "sql_truncated": res.truncated,
                "step_count": step_count,
                "steps": _record_step(
                    state,
                    "SQL Validation & Execution",
                    "completed",
                    f"Executed read-only SQL in {res.execution_ms} ms; returned {res.row_count} row(s).",
                    t0,
                ),
            }

        v_status = "rejected" if (res.validation and not res.validation.is_valid) else "execution_error"
        return {
            "generated_sql": res.sql,
            "sql_validation_status": v_status,
            "sql_error": res.error or "Unknown SQL error.",
            "sql_columns": [],
            "sql_rows": [],
            "sql_row_count": 0,
            "sql_truncated": False,
            "step_count": step_count,
            "steps": _record_step(
                state,
                "SQL Validation & Execution",
                "failed",
                res.error or "SQL failed.",
                t0,
            ),
        }

    def correct_sql(self, state: AnalystState) -> dict[str, Any]:
        """Step 5b: Ask the LLM to repair a failed SQL execution using the exact database error."""
        t0 = time.perf_counter()
        step_count = int(state.get("step_count", 0)) + 1
        retries = int(state.get("sql_retries", 0)) + 1
        failed_sql = state.get("generated_sql", "")
        err_msg = state.get("sql_error", "")
        question = state.get("rewritten_question") or state.get("question") or ""

        template = self.prompts.get("sql_correction", "")
        prompt = template.format(
            dialect=state.get("dialect", "sqlite"),
            question=question,
            failed_sql=failed_sql,
            error_message=err_msg,
            schema_context=state.get("schema_prompt_text", ""),
        )

        history = list(state.get("sql_correction_history") or [])
        try:
            llm = self._get_llm()
            raw_text, call_usage = invoke_llm_text(llm, prompt, "Fix the failed SQL query.")
            parsed = parse_json_response(raw_text)
            corrected_sql = str(parsed.get("sql") or raw_text).strip()
            fix_summary = str(parsed.get("fix_summary") or "Adjusted query syntax/columns based on error feedback.")
        except Exception as exc:
            corrected_sql = failed_sql
            fix_summary = f"Correction attempt failed: {exc}"
            call_usage = {}

        history.append(
            {
                "attempt": str(retries),
                "failed_sql": failed_sql,
                "error": err_msg,
                "corrected_sql": corrected_sql,
                "fix_summary": fix_summary,
            }
        )

        return {
            "generated_sql": corrected_sql,
            "sql_retries": retries,
            "sql_correction_history": history,
            "token_usage": _merge_usage(state.get("token_usage"), call_usage),
            "step_count": step_count,
            "steps": _record_step(
                state,
                f"SQL Self-Correction (Attempt {retries})",
                "completed",
                fix_summary,
                t0,
            ),
        }

    def analyze_python(self, state: AnalystState) -> dict[str, Any]:
        """Step 6: Run Pandas statistics, anomaly checks, or trend forecasts inside an isolated sandbox."""
        t0 = time.perf_counter()
        step_count = int(state.get("step_count", 0)) + 1
        rows = state.get("sql_rows") or []
        cols = state.get("sql_columns") or []
        question = state.get("rewritten_question") or state.get("question") or ""

        code = ""
        purpose = ""
        call_usage: dict[str, int] = {}

        template = self.prompts.get("python_analysis", "")
        sys_prompt = template.format(
            columns=cols,
            shape=f"({len(rows)}, {len(cols)})",
            sample_rows=json.dumps(rows[:3], default=str),
            question=question,
        )
        try:
            llm = self._get_llm()
            raw_text, call_usage = invoke_llm_text(llm, sys_prompt, "Write safe Pandas analysis code for df.")
            parsed = parse_json_response(raw_text)
            code = str(parsed.get("code") or "").strip()
            purpose = str(parsed.get("purpose") or "Pandas statistical analysis")
        except Exception:
            code = ""

        py_res = execute_python_analysis(
            code=code,
            rows=rows,
            question=question,
            purpose=purpose,
            settings=self.settings,
        )
        # If LLM-generated code had an AST/runtime error, run safe deterministic fallback
        if not py_res.success and code:
            py_res = execute_python_analysis(
                code=None,
                rows=rows,
                question=question,
                settings=self.settings,
            )

        status = "completed" if py_res.success else "failed"
        detail = py_res.purpose if py_res.success else (py_res.error or "Python sandbox failed.")
        return {
            "python_result": py_res.model_dump(),
            "token_usage": _merge_usage(state.get("token_usage"), call_usage),
            "step_count": step_count,
            "steps": _record_step(state, "Python Analysis Sandbox", status, detail, t0),
        }

    def generate_chart(self, state: AnalystState) -> dict[str, Any]:
        """Step 7: Build an interactive Plotly chart or KPI card from SQL/Python tabular results."""
        t0 = time.perf_counter()
        step_count = int(state.get("step_count", 0)) + 1

        py_res = state.get("python_result") or {}
        if py_res.get("success") and py_res.get("transformed_rows"):
            cols = py_res.get("transformed_columns") or []
            rows = py_res.get("transformed_rows") or []
        else:
            cols = state.get("sql_columns") or []
            rows = state.get("sql_rows") or []

        user_pref = state.get("preferred_chart") or "auto"
        pref_str = user_pref if user_pref != "auto" else (state.get("planned_chart_type") or "auto")
        try:
            pref_enum = ChartType(pref_str)
        except ValueError:
            pref_enum = ChartType.AUTO

        spec = build_chart_spec(
            columns=cols,
            rows=rows,
            question=state.get("rewritten_question") or state.get("question") or "",
            preferred_chart=pref_enum,
        )

        return {
            "chart_spec": spec.model_dump(),
            "step_count": step_count,
            "steps": _record_step(
                state,
                "Visualization Selection",
                "completed",
                f"Chart: {spec.chart_type.value} ({spec.reason})",
                t0,
            ),
        }

    def _format_schema_summary(self, source_id: str, source_label: str) -> str:
        """Build a concise Markdown summary of tables and columns for schema-only questions."""
        schema = self.manager.discover_schema(source_id)
        lines = [f"**Data Source:** {source_label} (`{schema.dialect}`)", ""]
        for tbl in schema.tables:
            cols_str = ", ".join(f"`{c.name}` ({c.data_type})" for c in tbl.columns)
            lines.append(f"- **{tbl.table_name}** ({tbl.row_count or 0} rows): {cols_str}")
        return "\n".join(lines)

    def explain_result(self, state: AnalystState) -> dict[str, Any]:
        """Step 8: Produce a grounded natural-language summary strictly from observed rows and metrics."""
        t0 = time.perf_counter()
        step_count = int(state.get("step_count", 0)) + 1
        intent = state.get("intent", "")
        question = state.get("question", "")
        source_name = state.get("source_name", "")
        is_demo = bool(state.get("is_demo_data", False))
        source_label = f"{source_name} [DEMO DATA]" if is_demo else source_name

        def _finish(answer_text: str, status: str, detail: str, error: str | None = None, usage: dict[str, int] | None = None) -> dict[str, Any]:
            out: dict[str, Any] = {
                "answer": answer_text,
                "messages": [AIMessage(content=answer_text)],
                "step_count": step_count,
                "steps": _record_step(state, "Result Validation & Explanation", status, detail, t0),
            }
            if error is not None:
                out["error"] = error
            if usage is not None:
                out["token_usage"] = usage
            return out

        if state.get("blocked_reason"):
            return _finish(state["blocked_reason"], "blocked", state["blocked_reason"])

        if intent == "llm_unavailable" and state.get("error"):
            msg = f"Configuration Error: {state['error']}"
            return _finish(msg, "failed", msg)

        if intent == "schema_question":
            source_id = state.get("source_id") or self.settings.app.default_source_id
            return _finish(self._format_schema_summary(source_id, source_label), "completed", "Explained database schema.")

        if state.get("sql_error"):
            err_answer = (
                f"I could not complete the query safely after {state.get('sql_retries', 0)} correction attempt(s).\n\n"
                f"**Error:** {state['sql_error']}\n\n"
                "Please check column/table names in the Schema Explorer or rephrase your question."
            )
            return _finish(err_answer, "failed", state["sql_error"], error=state["sql_error"])

        rows = state.get("sql_rows") or []
        row_count = int(state.get("sql_row_count", 0))
        py_res = state.get("python_result") or {}
        chart_spec = state.get("chart_spec") or {}

        external_note = None
        if any(w in question.lower() for w in ("benchmark", "industry", "market trend", "external")):
            external_note = fetch_external_benchmark_if_configured(question)

        py_summary = {
            "metrics": py_res.get("metrics", {}),
            "notes": py_res.get("summary_notes", []),
            "stdout": py_res.get("stdout", ""),
        }
        chart_summary = f"{chart_spec.get('chart_type', 'none')} — {chart_spec.get('reason', '')}" if chart_spec else "none"

        sys_prompt = self.prompts.get("explanation", "").format(
            question=state.get("rewritten_question") or question,
            source_label=source_label,
            sql=state.get("generated_sql", ""),
            row_count=row_count,
            data_preview=json.dumps(rows[:15], default=str),
            python_output=json.dumps(py_summary, default=str),
            chart_summary=chart_summary,
        )

        call_usage: dict[str, int] = {}
        try:
            llm = self._get_llm()
            answer, call_usage = invoke_llm_text(llm, sys_prompt, "Write the concise analytical explanation.")
            if external_note:
                answer = f"{answer}\n\n**External Benchmark (Research Agent MCP):**\n{external_note}"
        except Exception as exc:
            answer = f"Query succeeded on **{source_label}** returning {row_count} row(s). (Summary model call failed: {exc})"

        return _finish(
            answer,
            "completed",
            "Generated grounded natural-language explanation.",
            usage=_merge_usage(state.get("token_usage"), call_usage),
        )

    # --- Conditional Routers ---

    def route_after_understand(self, state: AnalystState) -> str:
        """Skip RAG/SQL cleanly when the question is blocked by guardrails or LLM is unavailable."""
        if state.get("blocked_reason") or state.get("intent") in {"unsafe_or_out_of_scope", "llm_unavailable"}:
            return "explain_result"
        return "retrieve_schema"

    def route_after_select(self, state: AnalystState) -> str:
        """Short-circuit schema-inspection questions directly to the formatted summary."""
        if state.get("error") or state.get("blocked_reason"):
            return "explain_result"
        if state.get("intent") == "schema_question":
            return "explain_result"
        return "generate_sql"

    def route_after_sql_exec(self, state: AnalystState) -> str:
        """Retry bounded SQL syntax errors, skip Python unless requested, and let charts.py check eligibility."""
        if state.get("sql_error"):
            retries = int(state.get("sql_retries", 0))
            step_count = int(state.get("step_count", 0))
            # Never retry queries explicitly rejected for write/security violations
            if (
                state.get("sql_validation_status") != "rejected"
                and retries < self.settings.agent.max_sql_retries
                and step_count < self.settings.agent.max_steps
            ):
                return "correct_sql"
            return "explain_result"

        row_count = int(state.get("sql_row_count", 0))
        if row_count == 0:
            return "explain_result"
        if state.get("needs_python") and state.get("include_python_analysis", True):
            return "analyze_python"
        if state.get("preferred_chart", "auto") != "none":
            return "generate_chart"
        return "explain_result"

    def route_after_python(self, state: AnalystState) -> str:
        """Proceed from Python analysis to chart selection unless charts are explicitly disabled."""
        if state.get("preferred_chart", "auto") != "none":
            return "generate_chart"
        return "explain_result"
