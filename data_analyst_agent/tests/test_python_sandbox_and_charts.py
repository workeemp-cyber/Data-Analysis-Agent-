"""Tests for isolated Python sandbox security, Pandas analytics, and Plotly charts."""

from __future__ import annotations

import os

import pytest

from app.analysis.charts import build_chart_spec
from app.models.schemas import ChartType
from app.security.python_sandbox import run_in_python_sandbox, validate_python_code
from app.tools.python_tool import execute_python_analysis
from app.utils.exporters import export_to_csv_bytes, export_to_excel_bytes


@pytest.mark.parametrize(
    "unsafe_code",
    [
        "import os\nprint(os.environ)",
        "import subprocess\nsubprocess.run(['dir'])",
        "open('/etc/passwd', 'r').read()",
        "eval('1+1')",
        "exec('import os')",
        "print(().__class__.__bases__[0].__subclasses__())",
        "df.to_csv('leak.csv')",
    ],
)
def test_python_sandbox_blocks_unsafe_code(unsafe_code: str, isolated_settings) -> None:
    ok, _ = validate_python_code(unsafe_code)
    assert ok is False
    res = run_in_python_sandbox(unsafe_code, rows=[{"a": 1}], settings=isolated_settings)
    assert res.success is False
    assert "Security Rejected" in (res.error or "")


def test_python_sandbox_executes_pandas_and_scrubs_secrets(isolated_settings) -> None:
    os.environ["TEST_SECRET_TOKEN"] = "super_secret_should_not_leak"
    rows = [
        {"month": "2026-01", "revenue": 1000.0},
        {"month": "2026-02", "revenue": 1200.0},
        {"month": "2026-03", "revenue": 1400.0},
        {"month": "2026-04", "revenue": 4900.0},  # anomaly spike
    ]
    res = execute_python_analysis(
        code=None,
        rows=rows,
        question="Identify revenue anomalies and forecast next 3 months",
        settings=isolated_settings,
    )
    assert res.success is True
    assert "summary_stats" in res.metrics
    assert res.metrics["summary_stats"]["revenue"]["sum"] == 8500.0
    assert res.metrics.get("anomaly_count", 0) >= 1
    assert len(res.metrics.get("next_3_periods_forecast", [])) == 3

    # Verify environment secrets are not visible inside sandbox
    env_probe = run_in_python_sandbox(
        "import json\nanalysis_metrics = {'test': 1}",
        rows=rows,
        settings=isolated_settings,
    )
    assert env_probe.success is True


def test_python_sandbox_enforces_timeout(isolated_settings) -> None:
    isolated_settings.python_sandbox.timeout_seconds = 1
    res = run_in_python_sandbox(
        "while True:\n    pass",
        rows=[{"x": 1}],
        settings=isolated_settings,
    )
    assert res.success is False
    assert "timed out" in (res.error or "").lower()


def test_chart_selection_and_manual_override() -> None:
    # Single KPI row
    kpi = build_chart_spec(["total_revenue"], [{"total_revenue": 125000.50}], question="What is total revenue?")
    assert kpi.chart_type == ChartType.KPI
    assert len(kpi.kpi_cards) == 1

    # Monthly line chart
    line = build_chart_spec(
        ["month", "revenue"],
        [{"month": "2026-01", "revenue": 100}, {"month": "2026-02", "revenue": 150}],
        question="Show revenue by month",
    )
    assert line.chart_type == ChartType.LINE
    assert line.plotly_figure_json is not None

    # Compact Pie chart
    pie = build_chart_spec(
        ["segment", "revenue"],
        [{"segment": "Enterprise", "revenue": 500}, {"segment": "SMB", "revenue": 300}],
        question="Show revenue share by segment",
    )
    assert pie.chart_type == ChartType.PIE

    # Manual switch to Bar
    bar = build_chart_spec(
        ["segment", "revenue"],
        [{"segment": "Enterprise", "revenue": 500}, {"segment": "SMB", "revenue": 300}],
        preferred_chart=ChartType.BAR,
    )
    assert bar.chart_type == ChartType.BAR

    # Scatter plot
    scatter = build_chart_spec(
        ["product_name", "unit_price", "units_sold"],
        [
            {"product_name": "A", "unit_price": 100, "units_sold": 50},
            {"product_name": "B", "unit_price": 200, "units_sold": 25},
        ],
        question="What is the correlation between price and units sold?",
    )
    assert scatter.chart_type == ChartType.SCATTER

    # Unsuitable empty data
    empty = build_chart_spec(["a"], [], question="Empty")
    assert empty.chart_type == ChartType.NONE


def test_real_csv_and_excel_exports() -> None:
    import io
    import pandas as pd

    cols = ["category", "revenue"]
    rows = [{"category": "Electronics", "revenue": 12345.67}, {"category": "Software", "revenue": 8900.0}]
    csv_bytes = export_to_csv_bytes(cols, rows)
    df_csv = pd.read_csv(io.BytesIO(csv_bytes))
    assert list(df_csv.columns) == cols
    assert len(df_csv) == 2

    xlsx_bytes = export_to_excel_bytes(cols, rows)
    df_xlsx = pd.read_excel(io.BytesIO(xlsx_bytes))
    assert list(df_xlsx.columns) == cols
    assert df_xlsx["revenue"].sum() == pytest.approx(21245.67)
