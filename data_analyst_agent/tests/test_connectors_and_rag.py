"""Tests for CSV/Excel uploads, schema discovery, and ChromaDB RAG retrieval."""

from __future__ import annotations

import io

import pandas as pd
import pytest

from app.models.schemas import ColumnSchema, DatabaseSchema, SourceType, TableSchema
from app.tools.sql_tool import execute_readonly_sql


def test_demo_database_schema_discovery(demo_manager) -> None:
    sources = demo_manager.list_sources()
    demo = next(s for s in sources if s.source_id == "demo_ecommerce")
    assert demo.is_demo is True

    schema = demo_manager.discover_schema("demo_ecommerce", force_refresh=True)
    names = {t.table_name for t in schema.tables}
    assert names == {"customers", "products", "orders", "order_items", "payments"}

    orders_tbl = next(t for t in schema.tables if t.table_name == "orders")
    assert orders_tbl.row_count == 560
    assert len(orders_tbl.sample_rows) == 3
    fk_cols = [c for c in orders_tbl.columns if c.foreign_keys]
    assert any(c.name == "customer_id" for c in fk_cols)


def test_csv_upload_and_query_isolation(demo_manager, isolated_settings) -> None:
    csv_bytes = b"Region,Monthly Sales,Units Sold\nWest,1200.50,15\nEast,2400.00,30\n"
    info = demo_manager.upload_spreadsheet("regional_sales.csv", csv_bytes, display_name="Regional Sales")
    assert info.is_demo is False
    assert info.source_type == SourceType.CSV
    assert info.table_count == 1

    schema = demo_manager.discover_schema(info.source_id)
    assert schema.tables[0].table_name == "regional_sales"
    col_names = [c.name for c in schema.tables[0].columns]
    assert col_names == ["region", "monthly_sales", "units_sold"]

    res = execute_readonly_sql(
        "SELECT SUM(monthly_sales) AS total FROM regional_sales",
        source_id=info.source_id,
        manager=demo_manager,
        settings=isolated_settings,
    )
    assert res.success is True
    assert res.rows[0]["total"] == pytest.approx(3600.50)

    # Cannot delete demo source
    with pytest.raises(ValueError):
        demo_manager.remove_source("demo_ecommerce")

    # Can remove uploaded source
    assert demo_manager.remove_source(info.source_id) is True


def test_excel_multisheet_upload(demo_manager, isolated_settings) -> None:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        pd.DataFrame({"Dept": ["Eng", "Sales"], "Budget": [50000, 35000]}).to_excel(writer, sheet_name="Budgets", index=False)
        pd.DataFrame({"Month": ["Jan", "Feb"], "Spend": [12000, 14500]}).to_excel(writer, sheet_name="Expenses", index=False)
    buf.seek(0)

    info = demo_manager.upload_spreadsheet("finance_2026.xlsx", buf.getvalue())
    assert info.source_type == SourceType.EXCEL
    assert info.table_count == 2

    schema = demo_manager.discover_schema(info.source_id)
    assert {t.table_name for t in schema.tables} == {"budgets", "expenses"}

    res = execute_readonly_sql(
        "SELECT SUM(spend) AS total_spend FROM expenses",
        source_id=info.source_id,
        manager=demo_manager,
        settings=isolated_settings,
    )
    assert res.success is True
    assert res.rows[0]["total_spend"] == 26500


def test_rag_retrieves_relevant_tables_and_glossary_even_on_50_tables(demo_manager, rag_index) -> None:
    schema = demo_manager.discover_schema("demo_ecommerce")
    ctx = rag_index.retrieve("What are our top 5 products by revenue?", schema=schema)
    retrieved_names = [t["table_name"] for t in ctx.tables]
    assert "products" in retrieved_names
    assert "orders" in retrieved_names or "order_items" in retrieved_names
    assert any(g["term"] == "Revenue" for g in ctx.glossary_terms)
    assert len(ctx.sql_examples) >= 1

    # Simulate a 55-table warehouse and confirm RAG selects only top-k relevant tables
    many_tables = [
        TableSchema(
            table_name=f"warehouse_log_{i}",
            row_count=100,
            description=f"Generic operational audit log table {i}",
            columns=[ColumnSchema(name="id", data_type="INTEGER", primary_key=True), ColumnSchema(name="created_at", data_type="TEXT")],
        )
        for i in range(52)
    ]
    many_tables.append(
        TableSchema(
            table_name="customer_invoices",
            row_count=500,
            description="Customer billing invoices with revenue amount and invoice date",
            columns=[ColumnSchema(name="invoice_id", data_type="INTEGER", primary_key=True), ColumnSchema(name="invoice_amount", data_type="REAL")],
        )
    )
    large_schema = DatabaseSchema(
        source_id="large_db",
        source_name="Large 53-Table DB",
        source_type=SourceType.SQLITE,
        dialect="sqlite",
        tables=many_tables,
    )
    large_ctx = rag_index.retrieve("Show total invoice amount revenue", schema=large_schema, top_k_tables=5)
    assert len(large_ctx.tables) <= 5
    assert any(t["table_name"] == "customer_invoices" for t in large_ctx.tables)
    # Verified demo SQL examples should NOT leak into unrelated large_db schema
    assert large_ctx.sql_examples == []
