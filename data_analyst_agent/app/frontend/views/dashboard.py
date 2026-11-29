"""Compact Overview dashboard view."""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from app.frontend.api_client import AnalystAPIClient, BackendAPIError
from app.frontend.components import safe_text, source_badge_html


def render_dashboard_page(
    client: AnalystAPIClient,
    sources: list[dict[str, Any]],
    settings_info: dict[str, Any],
) -> None:
    """Render concise active-source KPIs, table inventory, recent runs, and starter prompts."""
    st.title("Overview")

    active_src = next(
        (s for s in sources if s["source_id"] == st.session_state["selected_source_id"]),
        sources[0] if sources else None,
    )
    if not active_src:
        st.warning("No data sources connected.")
        return

    try:
        schema = client.get_schema(active_src["source_id"])
    except BackendAPIError as exc:
        st.error(str(exc))
        return

    tables = schema.get("tables", [])
    total_rows = sum(int(t.get("row_count") or 0) for t in tables)
    llm_cfg = settings_info.get("llm", {})
    key_ok = llm_cfg.get("groq_api_key_configured", False)

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.markdown(
            f"<div class='saas-card'><div class='kpi-label'>Active Dataset</div>"
            f"<div class='kpi-value' style='font-size:1.05rem'>{safe_text(active_src['name'])}</div>"
            f"{source_badge_html(active_src)}</div>",
            unsafe_allow_html=True,
        )
    with c2:
        st.markdown(
            f"<div class='saas-card'><div class='kpi-label'>Tables</div>"
            f"<div class='kpi-value'>{len(tables)}</div>"
            f"<div class='saas-muted'>Dialect: {safe_text(schema.get('dialect'))}</div></div>",
            unsafe_allow_html=True,
        )
    with c3:
        st.markdown(
            f"<div class='saas-card'><div class='kpi-label'>Total Records</div>"
            f"<div class='kpi-value'>{total_rows:,}</div>"
            f"<div class='saas-muted'>Indexed for RAG</div></div>",
            unsafe_allow_html=True,
        )
    with c4:
        st.markdown(
            f"<div class='saas-card'><div class='kpi-label'>LLM Status</div>"
            f"<div class='kpi-value' style='font-size:1.05rem'>{'Connected' if key_ok else 'API Key Missing'}</div>"
            f"<div class='saas-muted'>{safe_text(llm_cfg.get('model'))}</div></div>",
            unsafe_allow_html=True,
        )

    col_left, col_right = st.columns([1.35, 1])
    with col_left:
        st.subheader("Tables Summary")
        table_summary = [
            {
                "Table": t["table_name"],
                "Rows": t.get("row_count", 0),
                "Columns": len(t.get("columns", [])),
                "Description": t.get("description", ""),
            }
            for t in tables
        ]
        st.dataframe(pd.DataFrame(table_summary), use_container_width=True, hide_index=True, height=225)

        st.subheader("Recent Analyses")
        try:
            recent = client.get_history(limit=3)
            if not recent:
                st.info("No analyses yet. Click any prompt on the right to start.")
            else:
                for item in recent:
                    badge = (
                        '<span class="badge-demo">DEMO DATA</span>'
                        if item.get("is_demo_data")
                        else '<span class="badge-user">USER DATA</span>'
                    )
                    st.markdown(
                        f"<div class='saas-card'><strong>{safe_text(item['question'])}</strong><br/>"
                        f"{badge} &nbsp; <span class='saas-muted'>{safe_text(item['source_name'])} &bull; "
                        f"{item['row_count']} rows &bull; {item['chart_type']}</span></div>",
                        unsafe_allow_html=True,
                    )
        except BackendAPIError as exc:
            st.warning(str(exc))

    with col_right:
        st.subheader("Quick Questions")
        st.caption("Click any question to run it in AI Analyst.")
        for idx, q in enumerate(settings_info.get("sample_questions", [])[:5]):
            if st.button(q, key=f"quick_q_{idx}", use_container_width=True):
                st.session_state["pending_question"] = q
                st.session_state["page"] = "AI Analyst"
                st.rerun()
