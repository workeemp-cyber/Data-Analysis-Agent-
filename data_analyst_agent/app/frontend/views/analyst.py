"""AI Analyst interactive chat and Read-Only SQL Console view."""

from __future__ import annotations

import uuid
from typing import Any

import pandas as pd
import streamlit as st

from app.frontend.api_client import AnalystAPIClient, BackendAPIError
from app.frontend.components import render_response_artifacts, safe_text


def _render_chat_tab(
    client: AnalystAPIClient,
    active_src: dict[str, Any] | None,
    settings_info: dict[str, Any],
) -> None:
    """Render the distraction-free conversational AI analyst workspace."""
    sample_qs = settings_info.get("sample_questions", [])
    source_label = active_src["name"] if active_src else st.session_state["selected_source_id"]

    c_title, c_py, c_prompts, c_new, c_clear = st.columns(
        [2.7, 1.15, 1.0, 0.72, 0.72], vertical_alignment="center"
    )
    with c_title:
        st.caption(f"Dataset: **{safe_text(source_label)}** · Session `{st.session_state['session_id']}`")
    with c_py:
        include_py = st.toggle("Python Sandbox", value=True, key="analyst_py_toggle")
    with c_prompts:
        with st.popover("Prompts", use_container_width=True):
            st.caption("Click any question to run it:")
            for idx, q in enumerate(sample_qs):
                if st.button(q, key=f"pop_q_{idx}", use_container_width=True):
                    st.session_state["pending_question"] = q
                    st.rerun()
    with c_new:
        if st.button("New", use_container_width=True, help="Start a fresh chat session"):
            st.session_state["session_id"] = f"session_{uuid.uuid4().hex[:8]}"
            st.session_state["chat_turns"] = []
            st.rerun()
    with c_clear:
        if st.button("Clear", use_container_width=True, help="Clear current conversation"):
            try:
                client.clear_session(st.session_state["session_id"])
            except BackendAPIError:
                pass
            st.session_state["chat_turns"] = []
            st.rerun()

    if not st.session_state["chat_turns"]:
        st.markdown(
            f"<div class='saas-card'>"
            f"<h4>Ask anything about {safe_text(source_label)}</h4>"
            f"<p>Type a natural-language question below or try one of these quick prompts.</p>"
            f"</div>",
            unsafe_allow_html=True,
        )
        if sample_qs:
            q_cols = st.columns(2)
            for idx, q in enumerate(sample_qs[:4]):
                with q_cols[idx % 2]:
                    if st.button(q, key=f"starter_btn_{idx}", use_container_width=True):
                        st.session_state["pending_question"] = q
                        st.rerun()

    for idx, turn in enumerate(st.session_state["chat_turns"]):
        with st.chat_message("user"):
            st.markdown(turn["question"])
        with st.chat_message("assistant"):
            render_response_artifacts(client, turn["response"], idx, st.session_state["dark_mode"])

    user_input = st.chat_input("Ask an analytical question (follow-ups supported)...")
    question_to_run = st.session_state.pop("pending_question", None) or user_input

    if question_to_run:
        with st.chat_message("user"):
            st.markdown(question_to_run)
        with st.chat_message("assistant"):
            with st.spinner("Analyzing schema, generating read-only SQL, and preparing results..."):
                try:
                    resp = client.ask(
                        question=question_to_run,
                        source_id=st.session_state["selected_source_id"],
                        session_id=st.session_state["session_id"],
                        include_python_analysis=include_py,
                    )
                    st.session_state["chat_turns"].append({"question": question_to_run, "response": resp})
                    render_response_artifacts(
                        client,
                        resp,
                        len(st.session_state["chat_turns"]) - 1,
                        st.session_state["dark_mode"],
                    )
                except BackendAPIError as exc:
                    st.error(str(exc))


def _render_sql_console_tab(client: AnalystAPIClient) -> None:
    """Render a dedicated Read-Only SQL Console for testing queries and security rules."""
    st.caption(
        "Test direct `SELECT` or `WITH` queries against the active dataset. "
        "Write/destructive commands (`DROP`, `INSERT`, `UPDATE`, `DELETE`) are blocked by AST & engine guards."
    )
    sql_input = st.text_area(
        "Read-Only SQL Query",
        value=(
            "SELECT category, COUNT(*) AS products_count, "
            "ROUND(AVG(unit_price), 2) AS avg_price FROM products GROUP BY category;"
        ),
        height=110,
    )
    b1, b2, _ = st.columns([1.2, 1.4, 3.4])
    run_clicked = False
    with b1:
        if st.button("Execute SQL", type="primary", use_container_width=True):
            run_clicked = True
    with b2:
        if st.button("Test Write Block (DROP)", use_container_width=True):
            sql_input = "DROP TABLE orders;"
            run_clicked = True

    if run_clicked:
        try:
            st.session_state["last_sql_console_res"] = client.run_sql(
                sql_input, source_id=st.session_state["selected_source_id"]
            )
        except BackendAPIError as exc:
            st.error(str(exc))

    last_sql = st.session_state.get("last_sql_console_res")
    if last_sql:
        if last_sql.get("success"):
            st.success(f"Executed in {last_sql.get('execution_ms')} ms ({last_sql.get('row_count')} rows)")
            st.dataframe(pd.DataFrame(last_sql.get("rows", [])), use_container_width=True, hide_index=True, height=280)
        else:
            st.error(last_sql.get("error", "Query failed."))


def render_analyst_page(
    client: AnalystAPIClient,
    sources: list[dict[str, Any]],
    settings_info: dict[str, Any],
) -> None:
    """Render the main AI Analyst view with Chat and Direct SQL Console tabs."""
    st.title("AI Data Analyst")

    llm_cfg = settings_info.get("llm", {})
    if not llm_cfg.get("groq_api_key_configured", False):
        st.warning(
            f"GROQ_API_KEY is not set in `.env` (model: `{llm_cfg.get('model')}`). "
            "Configure GROQ_API_KEY for AI chat; schema inspection and Direct SQL Console remain available."
        )

    active_src = next(
        (s for s in sources if s["source_id"] == st.session_state["selected_source_id"]),
        sources[0] if sources else None,
    )
    tab_chat, tab_sql = st.tabs(["Chat Workspace", "Read-Only SQL Console"])
    with tab_chat:
        _render_chat_tab(client, active_src, settings_info)
    with tab_sql:
        _render_sql_console_tab(client)
