"""
LangGraph StateGraph Compiler, SqliteSaver Checkpointer, and Agent Runner.
"""

from __future__ import annotations

import sqlite3
import time
import uuid
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from app.agent.history_store import HistoryStore, get_history_store
from app.agent.llm_client import ChatModelProtocol
from app.agent.nodes import AnalystNodes
from app.agent.state import AnalystState
from app.connectors.manager import DataSourceManager, get_data_source_manager
from app.models.schemas import (
    AgentStepTrace,
    AskRequest,
    AskResponse,
    ChartSpec,
    PythonAnalysisResult,
    RetrievedContext,
)
from app.rag.schema_index import SchemaRAGIndex, get_schema_rag_index
from app.utils.config import Settings, get_settings
from app.utils.tracing import get_tracing_manager


class DataAnalystAgent:
    """Compiled LangGraph Data Analyst workflow with persistent session memory."""

    def __init__(
        self,
        settings: Settings | None = None,
        manager: DataSourceManager | None = None,
        rag_index: SchemaRAGIndex | None = None,
        history_store: HistoryStore | None = None,
        llm_override: ChatModelProtocol | None = None,
        in_memory_checkpointer: bool = False,
    ) -> None:
        self.settings = settings or get_settings()
        self.manager = manager or get_data_source_manager()
        self.rag = rag_index or get_schema_rag_index()
        self.history = history_store or get_history_store()
        self.tracing = get_tracing_manager()

        self.nodes = AnalystNodes(
            settings=self.settings,
            manager=self.manager,
            rag_index=self.rag,
            history_store=self.history,
            llm_override=llm_override,
        )

        if in_memory_checkpointer:
            self._ckpt_conn = sqlite3.connect(":memory:", check_same_thread=False)
        else:
            ckpt_path = self.settings.resolve_path(self.settings.storage.checkpoint_db_path)
            ckpt_path.parent.mkdir(parents=True, exist_ok=True)
            self._ckpt_conn = sqlite3.connect(str(ckpt_path), check_same_thread=False)

        self.checkpointer = SqliteSaver(self._ckpt_conn)
        self.graph = self._build_graph()

    def _build_graph(self):
        """Wire and compile the 9-node LangGraph workflow with bounded SQL retry loops."""
        builder = StateGraph(AnalystState)

        builder.add_node("understand_question", self.nodes.understand_question)
        builder.add_node("retrieve_schema", self.nodes.retrieve_schema)
        builder.add_node("select_schema", self.nodes.select_schema)
        builder.add_node("generate_sql", self.nodes.generate_sql)
        builder.add_node("validate_and_execute_sql", self.nodes.validate_and_execute_sql)
        builder.add_node("correct_sql", self.nodes.correct_sql)
        builder.add_node("analyze_python", self.nodes.analyze_python)
        builder.add_node("generate_chart", self.nodes.generate_chart)
        builder.add_node("explain_result", self.nodes.explain_result)

        builder.add_edge(START, "understand_question")
        builder.add_conditional_edges(
            "understand_question",
            self.nodes.route_after_understand,
            {
                "retrieve_schema": "retrieve_schema",
                "explain_result": "explain_result",
            },
        )
        builder.add_edge("retrieve_schema", "select_schema")
        builder.add_conditional_edges(
            "select_schema",
            self.nodes.route_after_select,
            {
                "generate_sql": "generate_sql",
                "explain_result": "explain_result",
            },
        )
        builder.add_edge("generate_sql", "validate_and_execute_sql")
        builder.add_conditional_edges(
            "validate_and_execute_sql",
            self.nodes.route_after_sql_exec,
            {
                "correct_sql": "correct_sql",
                "analyze_python": "analyze_python",
                "generate_chart": "generate_chart",
                "explain_result": "explain_result",
            },
        )
        builder.add_edge("correct_sql", "validate_and_execute_sql")
        builder.add_conditional_edges(
            "analyze_python",
            self.nodes.route_after_python,
            {
                "generate_chart": "generate_chart",
                "explain_result": "explain_result",
            },
        )
        builder.add_edge("generate_chart", "explain_result")
        builder.add_edge("explain_result", END)

        return builder.compile(checkpointer=self.checkpointer)

    def run(self, request: AskRequest, persist_history: bool = True) -> AskResponse:
        """Execute a natural-language analytical question end-to-end."""
        start = time.perf_counter()
        request_id = uuid.uuid4().hex[:12]

        try:
            source_info = self.manager.get_source_info(request.source_id)
        except Exception as exc:
            return AskResponse(
                request_id=request_id,
                session_id=request.session_id,
                source_id=request.source_id or "",
                source_name="Unknown",
                question=request.question,
                answer=f"Data source error: {exc}",
                error=str(exc),
                model_used=self.settings.groq_model,
            )

        # Reset all per-turn execution fields explicitly so SqliteSaver never
        # leaks prior-turn SQL rows, charts, or errors into the next turn.
        initial_state: AnalystState = {
            "request_id": request_id,
            "session_id": request.session_id,
            "source_id": source_info.source_id,
            "source_name": source_info.name,
            "dialect": source_info.dialect,
            "is_demo_data": source_info.is_demo,
            "question": request.question,
            "preferred_chart": request.preferred_chart.value,
            "include_python_analysis": request.include_python_analysis,
            "step_count": 0,
            "sql_retries": 0,
            "sql_correction_history": [],
            "steps": [],
            "token_usage": {},
            "blocked_reason": None,
            "error": None,
            "sql_error": None,
            "generated_sql": "",
            "sql_validation_status": "",
            "sql_columns": [],
            "sql_rows": [],
            "sql_row_count": 0,
            "sql_truncated": False,
            "retrieved_tables": [],
            "retrieved_glossary": [],
            "retrieved_examples": [],
            "selected_tables": [],
            "python_result": {},
            "chart_spec": {},
        }

        config: dict[str, Any] = {
            "configurable": {"thread_id": f"{request.session_id}:{source_info.source_id}"},
            "recursion_limit": max(25, self.settings.agent.max_steps * 3),
        }

        with self.tracing.trace_run(
            name="data_analyst_agent",
            session_id=request.session_id,
            user_input=request.question,
            metadata={"source_id": source_info.source_id, "model": self.settings.groq_model},
        ) as trace_ctx:
            final_state = self.graph.invoke(initial_state, config=config)
            self.tracing.log_event(
                trace_ctx,
                "agent_completed",
                {
                    "sql": final_state.get("generated_sql", ""),
                    "sql_retries": final_state.get("sql_retries", 0),
                    "row_count": final_state.get("sql_row_count", 0),
                    "token_usage": final_state.get("token_usage", {}),
                    "error": final_state.get("error"),
                },
            )
            trace_id = trace_ctx["summary"].get("trace_id")

        total_ms = round((time.perf_counter() - start) * 1000, 2)
        py_data = final_state.get("python_result") or {}
        chart_data = final_state.get("chart_spec") or {}

        response = AskResponse(
            request_id=request_id,
            session_id=request.session_id,
            source_id=source_info.source_id,
            source_name=source_info.name,
            is_demo_data=source_info.is_demo,
            question=request.question,
            rewritten_question=final_state.get("rewritten_question", request.question),
            answer=final_state.get("answer", "No response generated."),
            reasoning_summary=final_state.get("reasoning_summary", ""),
            intent=final_state.get("intent", ""),
            generated_sql=final_state.get("generated_sql", ""),
            sql_validation_status=final_state.get("sql_validation_status", ""),
            sql_retries=int(final_state.get("sql_retries", 0)),
            sql_correction_history=list(final_state.get("sql_correction_history") or []),
            columns=list(final_state.get("sql_columns") or []),
            rows=list(final_state.get("sql_rows") or []),
            row_count=int(final_state.get("sql_row_count", 0)),
            truncated=bool(final_state.get("sql_truncated", False)),
            retrieved_context=RetrievedContext(
                tables=list(final_state.get("retrieved_tables") or []),
                glossary_terms=list(final_state.get("retrieved_glossary") or []),
                sql_examples=list(final_state.get("retrieved_examples") or []),
            ),
            python_analysis=PythonAnalysisResult(**py_data) if py_data else PythonAnalysisResult(),
            chart=ChartSpec(**chart_data) if chart_data else ChartSpec(),
            steps=[AgentStepTrace(**s) for s in (final_state.get("steps") or [])],
            model_used=final_state.get("model_used") or self.settings.groq_model,
            total_duration_ms=total_ms,
            error=final_state.get("error"),
            trace_id=trace_id,
        )

        if persist_history:
            self.history.save_response(response)
        return response


_agent_instance: DataAnalystAgent | None = None


def get_analyst_agent() -> DataAnalystAgent:
    """Return the singleton DataAnalystAgent instance shared by FastAPI and MCP."""
    global _agent_instance
    if _agent_instance is None:
        _agent_instance = DataAnalystAgent()
    return _agent_instance
