"""Tests for strict Read-Only SQL validation and execution safeguards."""

from __future__ import annotations

import pytest

from app.security.sql_guard import validate_sql
from app.tools.sql_tool import execute_readonly_sql


@pytest.mark.parametrize(
    "unsafe_sql",
    [
        "INSERT INTO customers (customer_id, full_name) VALUES (999, 'Hack')",
        "UPDATE orders SET total_amount = 0 WHERE order_id = 1",
        "DELETE FROM orders WHERE order_id = 1",
        "DROP TABLE customers",
        "ALTER TABLE products ADD COLUMN hacked TEXT",
        "CREATE TABLE evil (id INT)",
        "TRUNCATE TABLE payments",
        "REPLACE INTO products (product_id, sku) VALUES (1, 'X')",
        "ATTACH DATABASE '/tmp/evil.db' AS evil",
        "PRAGMA table_info(orders)",
        "SELECT * FROM orders; DROP TABLE customers;",
        "SELECT 1; -- comment\n DELETE FROM orders",
        "/* stealth */ UPDATE orders SET status='cancelled'",
        "SELECT load_extension('evil.so')",
        "SELECT pg_sleep(10)",
        "",
        "   ",
    ],
)
def test_sql_guard_blocks_unsafe_and_multi_statements(unsafe_sql: str) -> None:
    res = validate_sql(unsafe_sql, dialect="sqlite")
    assert res.is_valid is False, f"Expected SQL to be blocked: {unsafe_sql}"


def test_sql_guard_allows_safe_select_and_cte_and_caps_limit() -> None:
    q1 = "SELECT category, COUNT(*) AS cnt FROM products GROUP BY category"
    r1 = validate_sql(q1, dialect="sqlite", max_rows=250)
    assert r1.is_valid is True
    assert "LIMIT 250" in r1.normalized_sql

    q2 = """
    WITH eligible AS (
        SELECT order_id, total_amount FROM orders WHERE status = 'completed'
    )
    SELECT COUNT(*) AS cnt, SUM(total_amount) AS rev FROM eligible LIMIT 50000;
    """
    r2 = validate_sql(q2, dialect="sqlite", max_rows=1000)
    assert r2.is_valid is True
    assert "1000" in r2.normalized_sql


def test_sql_tool_executes_valid_query_and_blocks_write(demo_manager, isolated_settings) -> None:
    ok_res = execute_readonly_sql(
        sql="SELECT COUNT(*) AS total_orders FROM orders",
        source_id="demo_ecommerce",
        manager=demo_manager,
        settings=isolated_settings,
    )
    assert ok_res.success is True
    assert ok_res.row_count == 1
    assert ok_res.rows[0]["total_orders"] == 560

    bad_res = execute_readonly_sql(
        sql="DROP TABLE orders",
        source_id="demo_ecommerce",
        manager=demo_manager,
        settings=isolated_settings,
    )
    assert bad_res.success is False
    assert "Rejected" in (bad_res.error or "")


def test_sqlite_engine_rejects_raw_write_even_if_bypassed(demo_manager) -> None:
    """Verify OS/driver-level ?mode=ro rejects writes even directly on the engine."""
    from sqlalchemy import text

    engine, _ = demo_manager.create_readonly_engine("demo_ecommerce")
    with pytest.raises(Exception):
        with engine.connect() as conn:
            conn.execute(text("DELETE FROM orders WHERE order_id = 1"))
    engine.dispose()
