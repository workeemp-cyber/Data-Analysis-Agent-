"""
CSV and Excel (.xlsx) export utilities for SQL and Python analysis results.
"""

from __future__ import annotations

import io
from typing import Any

import pandas as pd


def rows_to_dataframe(columns: list[str], rows: list[dict[str, Any]]) -> pd.DataFrame:
    """Convert row dictionaries into a DataFrame preserving explicit SQL column order."""
    if not rows:
        return pd.DataFrame(columns=columns)
    df = pd.DataFrame(rows)
    if columns:
        ordered = [c for c in columns if c in df.columns]
        extras = [c for c in df.columns if c not in ordered]
        df = df[ordered + extras]
    return df


def export_to_csv_bytes(columns: list[str], rows: list[dict[str, Any]]) -> bytes:
    """Export tabular rows to UTF-8 BOM CSV bytes (opens cleanly in Excel)."""
    df = rows_to_dataframe(columns, rows)
    return df.to_csv(index=False).encode("utf-8-sig")


def export_to_excel_bytes(
    columns: list[str],
    rows: list[dict[str, Any]],
    sheet_name: str = "Results",
) -> bytes:
    """Export tabular rows to formatted Excel (.xlsx) bytes."""
    df = rows_to_dataframe(columns, rows)
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        # Excel enforces a hard 31-character limit on worksheet tab names
        df.to_excel(writer, sheet_name=sheet_name[:31], index=False)
        worksheet = writer.sheets[sheet_name[:31]]
        # Auto-size column widths from headers and top 100 rows so values are legible
        for idx, col in enumerate(df.columns, start=1):
            max_len = max(
                [len(str(col))] + [len(str(v)) for v in df[col].head(100).tolist()]
            )
            col_letter = worksheet.cell(row=1, column=idx).column_letter
            worksheet.column_dimensions[col_letter].width = min(max_len + 4, 48)
    buffer.seek(0)
    return buffer.getvalue()
