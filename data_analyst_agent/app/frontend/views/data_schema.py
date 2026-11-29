"""Unified Data Sources, Schema Explorer, and Business Glossary view."""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from app.frontend.api_client import AnalystAPIClient, BackendAPIError
from app.frontend.components import safe_text, source_badge_html


def _render_sources_tab(client: AnalystAPIClient, sources: list[dict[str, Any]]) -> None:
    """Render side-by-side dataset upload/connection forms and connected sources list."""
    col_add, col_list = st.columns([1.05, 1], gap="large")

    with col_add:
        sub_up, sub_db = st.tabs(["Upload CSV / Excel", "Connect Database"])
        with sub_up:
            uploaded = st.file_uploader("Select file (.csv, .xlsx, .xls)", type=["csv", "xlsx", "xls"])
            custom_name = st.text_input("Display Name (optional)", placeholder="e.g., Q4 Sales Workbook")
            if st.button("Upload & Index Dataset", type="primary", disabled=(uploaded is None), use_container_width=True):
                if uploaded is not None:
                    with st.spinner("Staging dataset and updating ChromaDB schema index..."):
                        try:
                            info = client.upload_file(uploaded.name, uploaded.getvalue(), custom_name or None)
                            st.session_state["selected_source_id"] = info["source_id"]
                            st.success(f"Uploaded `{info['name']}` ({info['table_count']} table(s)).")
                            st.rerun()
                        except BackendAPIError as exc:
                            st.error(str(exc))

        with sub_db:
            db_type = st.selectbox("Database Engine", ["sqlite", "postgresql", "mysql"])
            conn_name = st.text_input("Connection Display Name", placeholder="e.g., Analytics Warehouse")
            if db_type == "sqlite":
                sqlite_path = st.text_input("SQLite File Path", placeholder="C:/path/to/database.db")
                payload: dict[str, Any] = {
                    "name": conn_name,
                    "source_type": "sqlite",
                    "sqlite_path": sqlite_path,
                }
            else:
                c1, c2 = st.columns(2)
                with c1:
                    host = st.text_input("Host", value="localhost")
                    database = st.text_input("Database Name")
                    username = st.text_input("Read-Only Username")
                with c2:
                    port = st.number_input("Port", value=5432 if db_type == "postgresql" else 3306, step=1)
                    password = st.text_input("Password", type="password")
                payload = {
                    "name": conn_name,
                    "source_type": db_type,
                    "host": host,
                    "port": int(port),
                    "database": database,
                    "username": username,
                    "password": password,
                }

            if st.button("Validate & Connect", type="primary", use_container_width=True):
                if not conn_name.strip():
                    st.error("Please enter a Connection Display Name.")
                else:
                    with st.spinner("Validating read-only connection and discovering schema..."):
                        try:
                            info = client.connect_database(payload)
                            st.session_state["selected_source_id"] = info["source_id"]
                            st.success(f"Connected `{info['name']}` ({info['table_count']} tables).")
                            st.rerun()
                        except BackendAPIError as exc:
                            st.error(str(exc))

    with col_list:
        st.subheader("Connected Sources")
        for src in sources:
            is_active = src["source_id"] == st.session_state["selected_source_id"]
            active_tag = " &nbsp;<span class='badge-accent'>ACTIVE</span>" if is_active else ""
            st.markdown(
                f"<div class='saas-card'>"
                f"<strong>{safe_text(src['name'])}</strong> &nbsp; {source_badge_html(src)}{active_tag}<br/>"
                f"<span class='saas-muted'>{safe_text(src.get('description'))}<br/>"
                f"Type: <code>{safe_text(src['source_type'])}</code> &bull; "
                f"Tables: <code>{src['table_count']}</code></span>"
                f"</div>",
                unsafe_allow_html=True,
            )
            b1, b2, b3 = st.columns(3)
            with b1:
                if st.button("Use Active" if not is_active else "Selected", key=f"use_{src['source_id']}", disabled=is_active, use_container_width=True):
                    st.session_state["selected_source_id"] = src["source_id"]
                    st.rerun()
            with b2:
                if st.button("Refresh", key=f"ref_{src['source_id']}", use_container_width=True):
                    try:
                        client.get_schema(src["source_id"], refresh=True)
                        st.success("Schema refreshed.")
                    except BackendAPIError as exc:
                        st.error(str(exc))
            with b3:
                if not src.get("is_demo"):
                    if st.button("Remove", key=f"del_{src['source_id']}", use_container_width=True):
                        try:
                            client.remove_source(src["source_id"])
                            if st.session_state["selected_source_id"] == src["source_id"]:
                                st.session_state["selected_source_id"] = "demo_ecommerce"
                            st.rerun()
                        except BackendAPIError as exc:
                            st.error(str(exc))


def _render_schema_tab(client: AnalystAPIClient, sources: list[dict[str, Any]]) -> None:
    """Render aligned table schema inspector and bounded sample row preview."""
    s_ids = [s["source_id"] for s in sources]
    s_map = {s["source_id"]: s["name"] for s in sources}
    cur_src_idx = (
        s_ids.index(st.session_state["selected_source_id"])
        if st.session_state["selected_source_id"] in s_ids
        else 0
    )

    c_src, c_ref = st.columns([4, 1], vertical_alignment="bottom")
    with c_src:
        selected = st.selectbox("Data Source", options=s_ids, index=cur_src_idx, format_func=lambda x: s_map.get(x, x))
    with c_ref:
        refresh_btn = st.button("Refresh", key="schema_refresh_btn", use_container_width=True)

    try:
        schema = client.get_schema(selected, refresh=refresh_btn)
    except BackendAPIError as exc:
        st.error(str(exc))
        return

    tables = schema.get("tables", [])
    if not tables:
        st.info("No tables found in this data source.")
        return

    c_tbl, c_meta = st.columns([2, 3], vertical_alignment="center")
    with c_tbl:
        selected_table_name = st.selectbox("Select Table", options=[t["table_name"] for t in tables])
        table_obj = next(t for t in tables if t["table_name"] == selected_table_name)
    with c_meta:
        st.markdown(
            f"<div class='saas-card' style='margin-bottom:0'>"
            f"<strong>{safe_text(table_obj['table_name'])}</strong> &nbsp; "
            f"<span class='saas-muted'>Rows: <strong>{table_obj.get('row_count', 'Unknown')}</strong> &bull; "
            f"Columns: <strong>{len(table_obj.get('columns', []))}</strong></span><br/>"
            f"<span class='saas-muted'>{safe_text(table_obj.get('description') or 'Inspected table metadata.')}</span>"
            f"</div>",
            unsafe_allow_html=True,
        )

    c_cols, c_samp = st.columns([1.05, 1], gap="medium")
    with c_cols:
        st.subheader("Columns & Keys")
        col_df = pd.DataFrame(
            [
                {
                    "Column": c["name"],
                    "Type": c["data_type"],
                    "PK": "Yes" if c["primary_key"] else "",
                    "FK": ", ".join(c.get("foreign_keys", [])),
                    "Nullable": c["nullable"],
                }
                for c in table_obj.get("columns", [])
            ]
        )
        st.dataframe(col_df, use_container_width=True, hide_index=True, height=260)
    with c_samp:
        st.subheader("Sample Rows")
        samples = table_obj.get("sample_rows", [])
        if samples:
            st.dataframe(pd.DataFrame(samples), use_container_width=True, hide_index=True, height=260)
        else:
            st.info("No sample rows available.")


def _render_glossary_tab(client: AnalystAPIClient) -> None:
    """Render side-by-side editable business glossary table and add-term form."""
    st.caption("Definitions below are indexed into ChromaDB and retrieved before SQL generation.")
    try:
        terms = client.get_glossary()
    except BackendAPIError as exc:
        st.error(str(exc))
        return

    c_tbl, c_form = st.columns([1.35, 1], gap="large")
    with c_tbl:
        st.dataframe(pd.DataFrame(terms), use_container_width=True, hide_index=True, height=340)
    with c_form:
        with st.form("add_glossary_term"):
            st.subheader("Add Metric Definition")
            g_term = st.text_input("Term Name", placeholder="e.g., High-Value Order")
            g_def = st.text_area("Definition", placeholder="Order with total_amount >= 1000 excluding cancelled orders.", height=80)
            g_rule = st.text_input("SQL Rule Hint", placeholder="total_amount >= 1000 AND LOWER(status) != 'cancelled'")
            g_tables = st.text_input("Related Tables", value="orders")
            if st.form_submit_button("Save & Re-Index Glossary", use_container_width=True):
                if g_term.strip() and g_def.strip():
                    updated = list(terms) + [
                        {
                            "term": g_term.strip(),
                            "definition": g_def.strip(),
                            "sql_rule": g_rule.strip(),
                            "related_tables": [x.strip() for x in g_tables.split(",") if x.strip()],
                            "synonyms": [],
                        }
                    ]
                    try:
                        client.update_glossary(updated)
                        st.success(f"Saved '{g_term}' to ChromaDB index.")
                        st.rerun()
                    except BackendAPIError as exc:
                        st.error(str(exc))


def render_data_schema_page(client: AnalystAPIClient, sources: list[dict[str, Any]]) -> None:
    """Render unified Data Sources, Schema Inspector, and Business Glossary workspace."""
    st.title("Data & Schema")
    t_src, t_sch, t_glo = st.tabs(["Sources & Upload", "Schema Explorer", "Business Glossary"])
    with t_src:
        _render_sources_tab(client, sources)
    with t_sch:
        _render_schema_tab(client, sources)
    with t_glo:
        _render_glossary_tab(client)
