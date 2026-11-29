"""Unified History & Settings view."""

from __future__ import annotations

from typing import Any

import streamlit as st

from app.frontend.api_client import AnalystAPIClient, BackendAPIError
from app.frontend.components import safe_text


def _render_history_tab(client: AnalystAPIClient) -> None:
    """Render side-by-side saved sessions and recent query audit log."""
    try:
        sessions = client.list_sessions()
        entries = client.get_history(limit=30)
    except BackendAPIError as exc:
        st.error(str(exc))
        return

    if not sessions:
        st.info("No analysis history recorded yet.")
        return

    c_sess, c_log = st.columns([1, 1.35], gap="large")
    with c_sess:
        st.subheader("Saved Sessions")
        for sess in sessions:
            sid = sess["session_id"]
            st.markdown(
                f"<div class='saas-card'>"
                f"<strong>Session <code>{safe_text(sid)}</code></strong><br/>"
                f"<span class='saas-muted'>{sess['message_count']} turn(s) &bull; "
                f"{safe_text(sess.get('last_source_name', ''))}</span>"
                f"</div>",
                unsafe_allow_html=True,
            )
            b1, b2 = st.columns(2)
            with b1:
                if st.button("Resume", key=f"res_{sid}", use_container_width=True):
                    sess_entries = client.get_history(session_id=sid, limit=50)
                    st.session_state["session_id"] = sid
                    st.session_state["chat_turns"] = [
                        {"question": e["question"], "response": e["response_payload"]}
                        for e in reversed(sess_entries)
                        if e.get("response_payload")
                    ]
                    if sess_entries:
                        st.session_state["selected_source_id"] = sess_entries[0]["source_id"]
                    st.session_state["page"] = "AI Analyst"
                    st.rerun()
            with b2:
                if st.button("Delete", key=f"clr_{sid}", use_container_width=True):
                    client.clear_session(sid)
                    st.rerun()

    with c_log:
        st.subheader("Recent Queries")
        for item in entries[:12]:
            with st.expander(f"{item['question']}  ({item['source_name']})"):
                st.markdown(item["answer"])
                if item.get("generated_sql"):
                    st.code(item["generated_sql"], language="sql")


def _render_settings_tab(client: AnalystAPIClient, settings_info: dict[str, Any]) -> None:
    """Render concise 2x2 runtime configuration and guardrail summary cards."""
    llm = settings_info.get("llm", {})
    agent_cfg = settings_info.get("agent", {})
    rag_cfg = settings_info.get("rag", {})
    sql_sec = settings_info.get("sql_security", {})
    py_sec = settings_info.get("python_sandbox", {})
    tracing = settings_info.get("tracing", {})

    c1, c2 = st.columns(2)
    with c1:
        st.markdown(
            f"<div class='saas-card'>"
            f"<h4>Model Configuration (Groq)</h4>"
            f"<p><strong>Provider:</strong> {safe_text(llm.get('provider'))} &bull; "
            f"<strong>Model:</strong> <code>{safe_text(llm.get('model'))}</code><br/>"
            f"<strong>Temp:</strong> {llm.get('temperature')} &bull; <strong>Max Tokens:</strong> {llm.get('max_tokens')}<br/>"
            f"<strong>API Key:</strong> {'Configured' if llm.get('groq_api_key_configured') else 'Missing'} "
            f"(<code>{safe_text(llm.get('groq_api_key_masked'))}</code>)</p>"
            f"</div>",
            unsafe_allow_html=True,
        )
        st.markdown(
            f"<div class='saas-card'>"
            f"<h4>Agent Limits & RAG Budget</h4>"
            f"<p><strong>Max Steps:</strong> {agent_cfg.get('max_steps')} &bull; "
            f"<strong>SQL Retries:</strong> {agent_cfg.get('max_sql_retries')}<br/>"
            f"<strong>Top-K Tables/Glossary/Examples:</strong> {rag_cfg.get('top_k_tables')} / "
            f"{rag_cfg.get('top_k_glossary')} / {rag_cfg.get('top_k_examples')}<br/>"
            f"<strong>Tool Timeout:</strong> {agent_cfg.get('tool_timeout_seconds')}s</p>"
            f"</div>",
            unsafe_allow_html=True,
        )
    with c2:
        st.markdown(
            f"<div class='saas-card'>"
            f"<h4>Read-Only SQL Guardrails</h4>"
            f"<p><strong>Read-Only:</strong> {sql_sec.get('read_only_enforced')} &bull; "
            f"<strong>Multi-Statements:</strong> {'Allowed' if sql_sec.get('allow_multiple_statements') else 'Blocked'}<br/>"
            f"<strong>Allowed:</strong> {', '.join(sql_sec.get('allowed_statements', []))}<br/>"
            f"<strong>Max Rows:</strong> {sql_sec.get('max_rows')} &bull; "
            f"<strong>Timeout:</strong> {sql_sec.get('query_timeout_seconds')}s</p>"
            f"</div>",
            unsafe_allow_html=True,
        )
        st.markdown(
            f"<div class='saas-card'>"
            f"<h4>Python Sandbox & Tracing</h4>"
            f"<p><strong>Timeout:</strong> {py_sec.get('timeout_seconds')}s &bull; "
            f"<strong>Memory Cap:</strong> {py_sec.get('max_memory_mb')} MB<br/>"
            f"<strong>Allowed Imports:</strong> {', '.join(py_sec.get('allowed_imports', []))}<br/>"
            f"<strong>Langfuse:</strong> {safe_text(tracing.get('status'))}</p>"
            f"</div>",
            unsafe_allow_html=True,
        )

    st.caption(f"FastAPI OpenAPI Docs: `{client.base_url}/docs`")


def render_history_settings_page(client: AnalystAPIClient, settings_info: dict[str, Any]) -> None:
    """Render unified Analysis History and Settings & Guardrails workspace."""
    st.title("History & Settings")
    t_hist, t_set = st.tabs(["Analysis History", "Settings & Guardrails"])
    with t_hist:
        _render_history_tab(client)
    with t_set:
        _render_settings_tab(client, settings_info)
