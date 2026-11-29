"""
Automatic & Manual Plotly Visualization Selection and Builder.

Rules:
- Avoids generating meaningless charts when data is unsuitable (e.g., empty,
  single string value, or wide directory listing with no numeric metric).
- Automatically selects Line (time series), Pie (share/distribution <= 8 rows),
  Scatter (correlation between 2 numeric metrics), Bar (categorical comparisons),
  or KPI summary cards (1-row multi-metric result).
- Supports manual override to any supported chart type (`bar`, `line`, `pie`,
  `scatter`, `kpi`, `table`).
"""

from __future__ import annotations

import json
import re
from typing import Any

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from app.models.schemas import ChartSpec, ChartType

_TIME_TOKEN_HINTS = {"date", "month", "year", "week", "day", "quarter", "period", "time", "timestamp"}
_METRIC_NAME_HINTS = {"revenue", "sales", "amount", "spend", "count", "total", "price", "qty", "quantity", "rate", "pct", "avg", "sum", "orders", "customers", "units"}
_ID_COL_HINTS = ("_id", "id", "sku", "zip", "postal")
_SHARE_QUESTION_HINTS = ("share", "distribution", "proportion", "percentage", "breakdown", "mix")
_SCATTER_QUESTION_HINTS = ("correlation", "relationship", "scatter", "versus", " vs ")
_LINE_QUESTION_HINTS = ("trend", "over time", "monthly", "daily", "weekly", "yearly", "last 12 months", "forecast")


def _is_time_column(col_name: str, series: pd.Series) -> bool:
    """Return True if a column represents a date, timestamp, or calendar period."""
    cname = col_name.lower()
    tokens = set(re.split(r"[^a-z0-9]+", cname)) - {""}
    if pd.api.types.is_datetime64_any_dtype(series):
        return True
    # Numeric columns (floats/ints like monthly_revenue, lifetime_spend, customers_this_month)
    # are metrics unless their column name is literally a calendar unit like year/quarter/month.
    if pd.api.types.is_numeric_dtype(series):
        return cname in {"year", "month", "quarter", "week", "day"}
    if tokens & _METRIC_NAME_HINTS:
        return False
    if tokens & _TIME_TOKEN_HINTS:
        return True
    sample = series.dropna().astype(str).head(5).tolist()
    if sample and all(re.match(r"^\d{4}-\d{2}(-\d{2})?$", s) for s in sample):
        return True
    return False


def _pick_columns(df: pd.DataFrame) -> tuple[list[str], list[str], list[str]]:
    """Classify DataFrame columns into time_cols, cat_cols, and metric_cols."""
    time_cols: list[str] = []
    cat_cols: list[str] = []
    metric_cols: list[str] = []

    for col in df.columns:
        s = df[col]
        cname = str(col).lower()
        if _is_time_column(cname, s):
            time_cols.append(str(col))
        elif pd.api.types.is_numeric_dtype(s):
            if any(cname == h or cname.endswith(h) for h in _ID_COL_HINTS):
                cat_cols.append(str(col))
            else:
                metric_cols.append(str(col))
        else:
            cat_cols.append(str(col))

    return time_cols, cat_cols, metric_cols


def select_chart_type(
    df: pd.DataFrame,
    question: str = "",
    preferred: ChartType = ChartType.AUTO,
) -> tuple[ChartType, str]:
    """Determine the best chart type for the given DataFrame and analytical question."""
    if preferred != ChartType.AUTO:
        return preferred, f"User selected {preferred.value} view."

    if df.empty:
        return ChartType.NONE, "No data rows available to visualize."

    time_cols, cat_cols, metric_cols = _pick_columns(df)
    q = question.lower()

    # Single-row aggregate output -> KPI summary cards (if numeric metrics exist)
    if len(df) == 1:
        if metric_cols:
            return ChartType.KPI, "Single-row aggregate result is best displayed as KPI cards."
        return ChartType.NONE, "Single non-numeric record is unsuitable for charting."

    # No numeric metrics -> table only
    if not metric_cols:
        return ChartType.TABLE, "Result contains no numeric metric columns suitable for plotting."

    # Wide customer/item listing with many rows and >4 descriptive columns -> table
    if len(cat_cols) >= 4 and len(df) > 25 and not time_cols:
        return ChartType.TABLE, "Detailed multi-column listing is clearer in tabular format."

    # Time series -> Line chart
    if time_cols and (len(df) >= 2 or any(h in q for h in _LINE_QUESTION_HINTS)):
        return ChartType.LINE, "Time-based series detected; line chart highlights trend over time."

    # Scatter plot when explicitly comparing 2 numeric variables without a primary category
    if len(metric_cols) >= 2 and (any(h in q for h in _SCATTER_QUESTION_HINTS) or (not cat_cols and not time_cols)):
        return ChartType.SCATTER, "Comparing two numeric variables using a scatter plot."

    # Pie chart for compact part-to-whole questions
    if (
        cat_cols
        and len(df) <= 8
        and any(h in q for h in _SHARE_QUESTION_HINTS)
        and (df[metric_cols[0]].dropna() >= 0).all()
    ):
        return ChartType.PIE, "Part-to-whole distribution across compact categories fits a pie chart."

    # Default categorical comparison -> Bar chart (if <= 30 categories)
    if (cat_cols or time_cols) and len(df) <= 30:
        return ChartType.BAR, "Categorical comparison is clearest as an interactive bar chart."

    return ChartType.TABLE, "Large tabular output displayed as a sortable data table."


def _build_kpi_spec(df: pd.DataFrame, question: str, reason: str, title: str) -> ChartSpec:
    """Create a KPI card summary specification from a single-row result."""
    row0 = df.iloc[0].to_dict()
    kpis = [{"label": col.replace("_", " ").title(), "value": row0.get(col)} for col in df.columns[:4]]
    return ChartSpec(
        recommended=True,
        chart_type=ChartType.KPI,
        title=title or _clean_title(question),
        reason=reason,
        kpi_cards=kpis,
    )


def _create_plotly_figure(
    df: pd.DataFrame,
    chart_type: ChartType,
    x_col: str,
    y_col: str,
    cat_cols: list[str],
    metric_cols: list[str],
    chart_title: str,
) -> tuple[go.Figure, str, str]:
    """Construct and style the Plotly figure matching the chosen chart_type."""
    palette = ["#2563EB", "#0EA5E9", "#10B981", "#F59E0B", "#6366F1", "#EC4899", "#14B8A6"]

    if chart_type == ChartType.LINE:
        plot_df = df.sort_values(by=x_col) if x_col in df.columns else df
        fig = px.line(plot_df, x=x_col, y=y_col, markers=True, title=chart_title, color_discrete_sequence=palette)
    elif chart_type == ChartType.PIE:
        names_col = cat_cols[0] if cat_cols else x_col
        fig = px.pie(df, names=names_col, values=y_col, title=chart_title, hole=0.38, color_discrete_sequence=palette)
        fig.update_traces(textposition="inside", textinfo="percent+label")
    elif chart_type == ChartType.SCATTER:
        sx = metric_cols[0]
        sy = metric_cols[1] if len(metric_cols) > 1 else metric_cols[0]
        hover_name = cat_cols[0] if cat_cols else None
        fig = px.scatter(df, x=sx, y=sy, hover_name=hover_name, title=chart_title, color_discrete_sequence=palette)
        x_col, y_col = sx, sy
    else:
        plot_df = df.head(25).copy()
        plot_df[x_col] = plot_df[x_col].astype(str)
        fig = px.bar(plot_df, x=x_col, y=y_col, title=chart_title, color_discrete_sequence=palette)

    fig.update_layout(
        template="plotly_white",
        margin=dict(l=36, r=24, t=54, b=42),
        title_font=dict(size=16),
        xaxis_title=x_col.replace("_", " ").title(),
        yaxis_title=y_col.replace("_", " ").title() if chart_type != ChartType.PIE else "",
        hovermode="closest",
    )
    return fig, x_col, y_col


def build_chart_spec(
    columns: list[str],
    rows: list[dict[str, Any]],
    question: str = "",
    preferred_chart: ChartType = ChartType.AUTO,
    title: str = "",
) -> ChartSpec:
    """Create a full Plotly ChartSpec (including serialized Plotly figure JSON) from query results."""
    if not rows or not columns:
        return ChartSpec(recommended=False, chart_type=ChartType.NONE, title=title or "No Data", reason="Empty result set.")

    df = pd.DataFrame(rows)
    for col in df.columns:
        if df[col].dtype == object:
            try:
                df[col] = pd.to_numeric(df[col])
            except (ValueError, TypeError):
                pass

    chart_type, reason = select_chart_type(df, question=question, preferred=preferred_chart)
    if chart_type in {ChartType.NONE, ChartType.TABLE}:
        return ChartSpec(recommended=False, chart_type=chart_type, title=title or _clean_title(question), reason=reason)

    time_cols, cat_cols, metric_cols = _pick_columns(df)
    if chart_type == ChartType.KPI:
        return _build_kpi_spec(df, question, reason, title)

    if not metric_cols:
        return ChartSpec(
            recommended=False,
            chart_type=ChartType.TABLE,
            title=title or _clean_title(question),
            reason="No numeric metric column available for plotting this chart type.",
        )

    non_id_cats = [c for c in cat_cols if not any(c.lower() == h or c.lower().endswith(h) for h in _ID_COL_HINTS)]
    primary_cat = non_id_cats[0] if non_id_cats else (cat_cols[0] if cat_cols else None)
    x_col = (
        time_cols[0]
        if (chart_type == ChartType.LINE and time_cols)
        else (primary_cat or (time_cols[0] if time_cols else metric_cols[0]))
    )
    y_col = metric_cols[1] if (x_col == metric_cols[0] and len(metric_cols) > 1) else metric_cols[0]
    chart_title = title or _clean_title(question) or f"{y_col.replace('_', ' ').title()} by {x_col.replace('_', ' ').title()}"

    fig, x_col, y_col = _create_plotly_figure(df, chart_type, x_col, y_col, cat_cols, metric_cols, chart_title)
    return ChartSpec(
        recommended=True,
        chart_type=chart_type,
        title=chart_title,
        x_col=x_col,
        y_col=y_col,
        y_cols=metric_cols,
        reason=reason,
        plotly_figure_json=json.loads(fig.to_json()),
    )


def _clean_title(question: str) -> str:
    """Convert the natural-language question into a clean chart title capped at 80 chars."""
    q = (question or "").strip().rstrip("?.!")
    if not q:
        return "Analytical Visualization"
    return q[:80] + ("..." if len(q) > 80 else "")
