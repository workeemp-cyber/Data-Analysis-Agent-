"""Shared Streamlit UI formatting, chart rendering, export buttons, and agent trace tabs."""

from __future__ import annotations

import html
from typing import Any

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from app.frontend.api_client import AnalystAPIClient, BackendAPIError


def safe_text(val: Any) -> str:
    """Escape HTML characters before embedding dynamic values into styled cards."""
    return html.escape(str(val if val is not None else ""))


def source_badge_html(source: dict[str, Any]) -> str:
    """Return a color-coded DEMO DATA or USER DATA pill badge."""
    if source.get("is_demo"):
        return '<span class="badge-demo">DEMO DATA</span>'
    return '<span class="badge-user">USER DATA</span>'


def format_kpi_value(val: Any) -> str:
    """Format numeric KPI values cleanly with thousand separators."""
    if isinstance(val, float):
        return f"{val:,.2f}"
    if isinstance(val, int):
        return f"{val:,}"
    return str(val)


def render_plotly_from_json(fig_json: dict[str, Any], dark_mode: bool, key: str) -> None:
    """Render a Plotly figure with balanced height and high-contrast colors."""
    fig = go.Figure(fig_json)
    font_color = "#F8FAFC" if dark_mode else "#0F172A"
    grid_color = "#334155" if dark_mode else "#E2E8F0"
    fig.update_layout(
        height=360,
        margin=dict(l=36, r=20, t=44, b=36),
        template="plotly_dark" if dark_mode else "plotly_white",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=font_color, size=12),
        title_font=dict(color=font_color, size=15),
        xaxis=dict(gridcolor=grid_color, tickfont=dict(color=font_color), title_font=dict(color=font_color)),
        yaxis=dict(gridcolor=grid_color, tickfont=dict(color=font_color), title_font=dict(color=font_color)),
        legend=dict(font=dict(color=font_color)),
    )
    st.plotly_chart(fig, use_container_width=True, key=key)


def _render_chart_section(
    client: AnalystAPIClient,
    resp: dict[str, Any],
    active_cols: list[str],
    active_rows: list[dict[str, Any]],
    turn_idx: int,
    dark_mode: bool,
) -> None:
    """Render either KPI cards or an interactive Plotly chart with a manual chart-type switcher."""
    req_id = resp.get("request_id", f"turn_{turn_idx}")
    chart_spec = resp.get("chart") or {}
    default_chart = chart_spec.get("chart_type", "auto")
    chart_options = ["auto", "bar", "line", "pie", "scatter", "kpi", "table"]
    current_choice = st.session_state["chart_overrides"].get(
        req_id, default_chart if default_chart in chart_options else "auto"
    )

    c_left, c_right = st.columns([3.2, 1], vertical_alignment="center")
    with c_right:
        chosen_type = st.selectbox(
            "Chart View",
            options=chart_options,
            index=chart_options.index(current_choice) if current_choice in chart_options else 0,
            key=f"chart_sel_{req_id}_{turn_idx}",
            label_visibility="collapsed",
        )

    if chosen_type != st.session_state["chart_overrides"].get(req_id, default_chart):
        st.session_state["chart_overrides"][req_id] = chosen_type
        if chosen_type == "auto":
            st.session_state.pop(f"custom_chart_{req_id}", None)
        else:
            try:
                st.session_state[f"custom_chart_{req_id}"] = client.render_chart(
                    columns=active_cols,
                    rows=active_rows,
                    chart_type=chosen_type,
                    question=resp.get("question", ""),
                )
            except BackendAPIError as exc:
                st.warning(str(exc))

    active_chart = st.session_state.get(f"custom_chart_{req_id}", chart_spec)
    ctype = active_chart.get("chart_type", "none")

    with c_left:
        if active_chart.get("reason"):
            st.caption(f"Chart Mode: **{ctype.upper()}** — {active_chart.get('reason')}")

    if ctype == "kpi" and active_chart.get("kpi_cards"):
        cards = active_chart["kpi_cards"]
        for col_ui, card in zip(st.columns(len(cards)), cards):
            with col_ui:
                st.markdown(
                    f"""
                    <div class="saas-card">
                        <div class="kpi-label">{safe_text(card.get('label'))}</div>
                        <div class="kpi-value">{safe_text(format_kpi_value(card.get('value')))}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
    elif active_chart.get("plotly_figure_json"):
        render_plotly_from_json(
            active_chart["plotly_figure_json"],
            dark_mode=dark_mode,
            key=f"plot_{req_id}_{turn_idx}_{ctype}",
        )


def _render_results_and_exports(
    client: AnalystAPIClient,
    resp: dict[str, Any],
    use_py_rows: bool,
    active_cols: list[str],
    active_rows: list[dict[str, Any]],
    turn_idx: int,
) -> None:
    """Render tabular SQL/Python output alongside real CSV and Excel download buttons."""
    req_id = resp.get("request_id", f"turn_{turn_idx}")
    sql_rows = resp.get("rows") or []
    sql_cols = resp.get("columns") or []
    if not sql_rows:
        return

    with st.expander(f"Results Table ({resp.get('row_count', len(sql_rows))} rows)", expanded=(len(sql_rows) <= 10)):
        tbl_height = 240 if len(sql_rows) > 6 else None
        if use_py_rows:
            tab_sql, tab_py = st.tabs(["SQL Results", "Python Analysis Table"])
            with tab_sql:
                st.dataframe(pd.DataFrame(sql_rows), use_container_width=True, hide_index=True, height=tbl_height)
            with tab_py:
                st.dataframe(pd.DataFrame(active_rows), use_container_width=True, hide_index=True, height=tbl_height)
        else:
            st.dataframe(pd.DataFrame(sql_rows), use_container_width=True, hide_index=True, height=tbl_height)

        export_specs = [
            ("Export CSV", "csv", "text/csv", "csv", f"sql_{req_id}", sql_cols, sql_rows),
            (
                "Export Excel",
                "excel",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "xlsx",
                f"sql_{req_id}",
                sql_cols,
                sql_rows,
            ),
        ]
        if use_py_rows:
            export_specs.append(
                (
                    "Analyzed Excel",
                    "excel",
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    "xlsx",
                    f"analyzed_{req_id}",
                    active_cols,
                    active_rows,
                )
            )

        cols_ui = st.columns([1.0, 1.05, 1.2, 2.75])
        for idx, (label, fmt, mime, ext, prefix, c_list, r_list) in enumerate(export_specs):
            with cols_ui[idx]:
                try:
                    payload_bytes = client.export_data(fmt, c_list, r_list, filename_prefix=prefix)
                    st.download_button(
                        label,
                        data=payload_bytes,
                        file_name=f"{prefix}_results.{ext}",
                        mime=mime,
                        key=f"dl_{prefix}_{ext}_{turn_idx}",
                        use_container_width=True,
                    )
                except BackendAPIError as exc:
                    st.error(str(exc))


def _render_agent_work_tabs(resp: dict[str, Any], py_res: dict[str, Any]) -> None:
    """Display transparent agent reasoning, SQL, Python sandbox code, RAG hits, and trace steps."""
    with st.expander("Agent Work & Transparency (SQL, RAG Context, Python, Trace)", expanded=False):
        t_sql, t_py, t_rag, t_trace = st.tabs(
            ["Reasoning & SQL", "Python Sandbox", "Schema & Glossary RAG", "Execution Trace"]
        )

        with t_sql:
            if resp.get("reasoning_summary"):
                st.markdown(f"**Plan:** {resp['reasoning_summary']}")
            if resp.get("rewritten_question") and resp["rewritten_question"] != resp.get("question"):
                st.markdown(f"**Resolved Follow-up:** `{resp['rewritten_question']}`")
            st.markdown(
                f"**Validation Status:** `{resp.get('sql_validation_status') or 'N/A'}` "
                f"&nbsp;|&nbsp; **Self-Correction Attempts:** `{resp.get('sql_retries', 0)}`"
            )
            if resp.get("generated_sql"):
                st.code(resp["generated_sql"], language="sql")
            for attempt in resp.get("sql_correction_history") or []:
                st.info(
                    f"Attempt {attempt.get('attempt')}: {attempt.get('fix_summary')}\n\n"
                    f"Previous Error: {attempt.get('error')}"
                )

        with t_py:
            if py_res.get("executed"):
                st.markdown(
                    f"**Status:** {'Succeeded' if py_res.get('success') else 'Failed'} "
                    f"({py_res.get('execution_ms', 0)} ms)"
                )
                if py_res.get("purpose"):
                    st.caption(py_res["purpose"])
                for note in py_res.get("summary_notes") or []:
                    st.markdown(f"- {note}")
                if py_res.get("metrics"):
                    st.markdown("**Computed Metrics:**")
                    st.json(py_res["metrics"])
                if py_res.get("code"):
                    st.markdown("**Executed Sandbox Script:**")
                    st.code(py_res["code"], language="python")
            else:
                st.info("Python sandbox was not required for this query.")

        with t_rag:
            rag_ctx = resp.get("retrieved_context") or {}
            tbls = rag_ctx.get("tables", [])
            gloss = rag_ctx.get("glossary_terms", [])
            exs = rag_ctx.get("sql_examples", [])
            if tbls:
                st.markdown("**Retrieved Tables:**")
                st.dataframe(
                    pd.DataFrame(
                        [
                            {
                                "Table": t.get("table_name"),
                                "Rows": t.get("row_count"),
                                "Relevance Score": t.get("score"),
                            }
                            for t in tbls
                        ]
                    ),
                    use_container_width=True,
                )
            if gloss:
                st.markdown("**Retrieved Glossary Definitions:**")
                st.dataframe(
                    pd.DataFrame(
                        [
                            {
                                "Term": g.get("term"),
                                "Definition": g.get("definition"),
                                "SQL Rule": g.get("sql_rule"),
                            }
                            for g in gloss
                        ]
                    ),
                    use_container_width=True,
                )
            if exs:
                st.markdown("**Matched Verified SQL Examples:**")
                for ex in exs:
                    st.markdown(f"- *{ex.get('question')}*")

        with t_trace:
            if resp.get("steps"):
                st.dataframe(pd.DataFrame(resp["steps"]), use_container_width=True)
            else:
                st.info("No trace steps recorded.")


def render_response_artifacts(
    client: AnalystAPIClient,
    resp: dict[str, Any],
    turn_idx: int,
    dark_mode: bool,
) -> None:
    """Render one assistant turn: badge header, narrative answer, chart, table/exports, and work trace."""
    src_badge = (
        '<span class="badge-demo">DEMO DATA</span>'
        if resp.get("is_demo_data")
        else '<span class="badge-user">USER DATA</span>'
    )
    st.markdown(
        f"{src_badge} &nbsp; <span class='saas-muted'>Source: <strong>{safe_text(resp.get('source_name'))}</strong> "
        f"&bull; Model: <code>{safe_text(resp.get('model_used'))}</code> &bull; {resp.get('total_duration_ms', 0)} ms</span>",
        unsafe_allow_html=True,
    )
    st.markdown("")

    if resp.get("error") and not resp.get("rows"):
        st.error(resp["answer"])
    else:
        st.markdown(resp.get("answer", ""))

    py_res = resp.get("python_analysis") or {}
    use_py_rows = bool(py_res.get("success") and py_res.get("transformed_rows"))
    active_cols = py_res.get("transformed_columns") if use_py_rows else (resp.get("columns") or [])
    active_rows = py_res.get("transformed_rows") if use_py_rows else (resp.get("rows") or [])

    if active_rows and active_cols:
        _render_chart_section(client, resp, active_cols, active_rows, turn_idx, dark_mode)

    _render_results_and_exports(client, resp, use_py_rows, active_cols, active_rows, turn_idx)
    _render_agent_work_tabs(resp, py_res)
