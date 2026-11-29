"""
RiSE Data Analyst Agent - Streamlit SaaS Frontend Entrypoint.

Communicates exclusively with the FastAPI backend via AnalystAPIClient.
"""

from __future__ import annotations

import uuid
from typing import Any

import streamlit as st

from app.frontend.api_client import AnalystAPIClient, BackendAPIError
from app.frontend.components import source_badge_html
from app.frontend.theme import get_theme_css
from app.frontend.views.analyst import render_analyst_page
from app.frontend.views.dashboard import render_dashboard_page
from app.frontend.views.data_schema import render_data_schema_page
from app.frontend.views.history_settings import render_history_settings_page

st.set_page_config(
    page_title="RiSE Data Analyst Agent",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

NAV_ITEMS: list[tuple[str, str]] = [
    ("AI Analyst", "💬 AI Analyst"),
    ("Overview", "📊 Overview"),
    ("Data & Schema", "🗄️ Data & Schema"),
    ("History & Settings", "⚙️ History & Settings"),
]


def _init_state() -> None:
    """Initialize Streamlit session state defaults once per browser session."""
    defaults: dict[str, Any] = {
        "page": "AI Analyst",
        "dark_mode": False,
        "session_id": f"session_{uuid.uuid4().hex[:8]}",
        "selected_source_id": "demo_ecommerce",
        "chat_turns": [],
        "pending_question": None,
        "chart_overrides": {},
        "last_sql_console_res": None,
    }
    for key, val in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = val


def main() -> None:
    """Render the sidebar navigation shell and route to the active frontend view."""
    _init_state()
    st.markdown(get_theme_css(st.session_state["dark_mode"]), unsafe_allow_html=True)
    client = AnalystAPIClient()

    with st.sidebar:
        st.markdown("## 📊 RiSE Analyst")
        st.caption("Autonomous AI Data Analyst")

        # Views live in views/ instead of pages/ so Streamlit does not auto-render a duplicate sidebar menu
        for page_key, page_label in NAV_ITEMS:
            is_active = st.session_state["page"] == page_key
            if st.button(
                page_label,
                key=f"nav_{page_key}",
                type="primary" if is_active else "secondary",
                use_container_width=True,
            ):
                st.session_state["page"] = page_key
                st.rerun()

        st.divider()
        try:
            health = client.health()
            sources = client.list_sources()
            settings_info = client.get_settings()
        except BackendAPIError as exc:
            st.error(f"Backend Offline: {exc}")
            st.info("Start with `python run.py`.")
            return

        if sources:
            src_ids = [s["source_id"] for s in sources]
            src_labels = {s["source_id"]: s["name"] for s in sources}
            cur_idx = (
                src_ids.index(st.session_state["selected_source_id"])
                if st.session_state["selected_source_id"] in src_ids
                else 0
            )
            chosen_src_id = st.selectbox(
                "Active Dataset",
                options=src_ids,
                index=cur_idx,
                format_func=lambda sid: src_labels.get(sid, sid),
            )
            if chosen_src_id != st.session_state["selected_source_id"]:
                st.session_state["selected_source_id"] = chosen_src_id
                st.rerun()
            active_src = next((s for s in sources if s["source_id"] == chosen_src_id), sources[0])
            st.markdown(source_badge_html(active_src), unsafe_allow_html=True)

        st.divider()
        dark_toggle = st.toggle("Dark Mode", value=st.session_state["dark_mode"], key="sidebar_dark_toggle")
        if dark_toggle != st.session_state["dark_mode"]:
            st.session_state["dark_mode"] = dark_toggle
            st.rerun()

        st.caption(f"🟢 Connected · `{health.get('groq_model')}`")

    page = st.session_state["page"]
    if page == "AI Analyst":
        render_analyst_page(client, sources, settings_info)
    elif page == "Overview":
        render_dashboard_page(client, sources, settings_info)
    elif page == "Data & Schema":
        render_data_schema_page(client, sources)
    else:
        render_history_settings_page(client, settings_info)


if __name__ == "__main__":
    main()
