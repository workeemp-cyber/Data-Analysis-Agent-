"""Shared test fixtures and deterministic test LLM double."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, BaseMessage

from app.agent.history_store import HistoryStore
from app.connectors.manager import DataSourceManager
from app.rag.schema_index import SchemaRAGIndex
from app.utils.config import Settings, StorageConfig


class DeterministicTestLLM:
    """
    Test-only deterministic model implementing ChatModelProtocol.
    Allows full end-to-end testing of LangGraph routing, SQL correction loops,
    ChromaDB RAG prompts, Python sandbox execution, and checkpoint memory
    without calling external Groq endpoints during unit/CI tests.
    """

    def __init__(self, force_first_sql_error: bool = False, always_fail_sql: bool = False) -> None:
        self.force_first_sql_error = force_first_sql_error
        self.always_fail_sql = always_fail_sql
        self.sql_attempts = 0
        self.last_user_prompts: list[str] = []

    def invoke(self, messages: list[BaseMessage]) -> AIMessage:
        sys_msg = str(messages[0].content)
        usr_msg = str(messages[-1].content)
        self.last_user_prompts.append(usr_msg)

        sys_lower = sys_msg.strip().lower()

        # 1. Question understanding stage
        if sys_lower.startswith("you are an analytical planner"):
            q_match = re.search(r"Current User Question:\s*(.+)$", usr_msg, re.DOTALL)
            q = (q_match.group(1).strip() if q_match else usr_msg).strip()
            ql = q.lower()

            if "what tables" in ql or "describe schema" in ql or "list columns" in ql:
                return AIMessage(
                    content=json.dumps(
                        {
                            "intent": "schema_question",
                            "needs_python": False,
                            "needs_chart": False,
                            "preferred_chart_type": "none",
                            "rewritten_question": q,
                            "reasoning_summary": "Inspect database schema directly without running analytical SQL.",
                            "target_concepts": ["tables", "columns"],
                        }
                    )
                )

            # Follow-up resolution check
            rewritten = q
            if "break it down by month" in ql and "total revenue" in usr_msg.lower():
                rewritten = "Show monthly total revenue excluding cancelled and refunded orders"
            elif "by category" in ql and "revenue" in usr_msg.lower() and "product" not in ql:
                rewritten = "Compare total revenue across product categories"

            needs_py = any(
                k in ql
                for k in (
                    "anomaly", "anomalies", "outlier", "forecast", "predict",
                    "std", "standard deviation", "median", "correlation",
                    "percentage", "share", "statistical", "relationship",
                )
            )
            chart_hint = "auto"
            if "pie" in ql or "share" in ql or "distribution" in ql:
                chart_hint = "pie"
            elif "correlation" in ql or "relationship" in ql:
                chart_hint = "scatter"

            return AIMessage(
                content=json.dumps(
                    {
                        "intent": "sql_plus_python" if needs_py else "sql_analysis",
                        "needs_python": needs_py,
                        "needs_chart": True,
                        "preferred_chart_type": chart_hint,
                        "rewritten_question": rewritten,
                        "reasoning_summary": f"Retrieve relevant tables and glossary rules for '{rewritten}', run read-only SQL, and visualize results.",
                        "target_concepts": [rewritten],
                    }
                )
            )

        # 2. SQL Correction stage
        if sys_lower.startswith("your previous") and "failed" in sys_lower:
            if self.always_fail_sql:
                return AIMessage(
                    content=json.dumps(
                        {
                            "sql": "SELECT nonexistent_column_still_bad FROM orders",
                            "fix_summary": "Attempted column fix (still invalid for negative bound test).",
                        }
                    )
                )
            return AIMessage(
                content=json.dumps(
                    {
                        "sql": "SELECT ROUND(SUM(total_amount), 2) AS total_revenue FROM orders WHERE LOWER(status) NOT IN ('cancelled', 'refunded')",
                        "fix_summary": "Replaced missing column with verified column `total_amount` from orders.",
                    }
                )
            )

        # 3. SQL Generation stage
        if sys_lower.startswith("you are an expert sql analyst"):
            self.sql_attempts += 1
            if self.always_fail_sql:
                return AIMessage(
                    content=json.dumps(
                        {
                            "sql": "SELECT nonexistent_col FROM orders",
                            "selected_tables": ["orders"],
                            "reasoning_summary": "Intentionally broken SQL for testing bounded retry failure.",
                        }
                    )
                )
            if self.force_first_sql_error and self.sql_attempts == 1:
                return AIMessage(
                    content=json.dumps(
                        {
                            "sql": "SELECT SUM(wrong_revenue_col) AS total_revenue FROM orders",
                            "selected_tables": ["orders"],
                            "reasoning_summary": "Initial query with wrong column name to test SQL self-correction.",
                        }
                    )
                )
            q_match = re.search(r"Question:\s*(.+)$", usr_msg, re.DOTALL)
            q = (q_match.group(1).strip() if q_match else usr_msg).lower()
            sql, tables = self._route_question_to_sql(q, sys_msg)
            return AIMessage(
                content=json.dumps(
                    {
                        "sql": sql,
                        "selected_tables": tables,
                        "reasoning_summary": f"Generated read-only SELECT query over {', '.join(tables)}.",
                    }
                )
            )

        # 4. Python Analysis code generation stage
        if sys_lower.startswith("you are a python data analysis engineer"):
            # Let deterministic sandbox builder or clean code run
            return AIMessage(content=json.dumps({"code": "", "purpose": "Run statistical Pandas summary"}))

        # 5. Explanation stage
        if sys_lower.startswith("you are a clear, accurate business data analyst"):
            rows_match = re.search(r"SQL Row Count:\s*(\d+)", sys_msg)
            rc = rows_match.group(1) if rows_match else "0"
            preview_match = re.search(r"Data Preview:\s*(\[[\s\S]*?\])\nPython Analysis", sys_msg)
            preview = preview_match.group(1) if preview_match else "[]"
            return AIMessage(
                content=f"Analysis completed successfully across {rc} row(s). Key data summary: {preview[:250]}"
            )

        return AIMessage(content="{}")

    def _route_question_to_sql(self, q: str, sys_msg: str) -> tuple[str, list[str]]:
        # Handle custom uploaded tables cleanly
        if "orders" not in sys_msg.lower() and "sales_csv" in sys_msg.lower():
            return "SELECT * FROM sales_csv LIMIT 50", ["sales_csv"]

        if "top 5 products" in q or ("5 products" in q and "revenue" in q):
            return (
                "SELECT p.product_name, p.category, ROUND(SUM(oi.line_total), 2) AS product_revenue, "
                "SUM(oi.quantity) AS units_sold FROM order_items oi JOIN products p ON oi.product_id = p.product_id "
                "JOIN orders o ON oi.order_id = o.order_id WHERE LOWER(o.status) NOT IN ('cancelled', 'refunded') "
                "GROUP BY p.product_id, p.product_name, p.category ORDER BY product_revenue DESC LIMIT 5",
                ["order_items", "products", "orders"],
            )
        if "customer segment" in q or "segment" in q:
            return (
                "SELECT c.segment, COUNT(DISTINCT o.order_id) AS orders_count, ROUND(SUM(o.total_amount), 2) AS revenue, "
                "ROUND(AVG(o.total_amount), 2) AS avg_order_value FROM customers c JOIN orders o ON c.customer_id = o.customer_id "
                "WHERE LOWER(o.status) NOT IN ('cancelled', 'refunded') GROUP BY c.segment ORDER BY revenue DESC",
                ["customers", "orders"],
            )
        if "average order value" in q or "aov" in q:
            return (
                "SELECT ROUND(SUM(total_amount) * 1.0 / COUNT(DISTINCT order_id), 2) AS average_order_value, "
                "COUNT(DISTINCT order_id) AS eligible_orders FROM orders WHERE LOWER(status) NOT IN ('cancelled', 'refunded')",
                ["orders"],
            )
        if "which month had the highest revenue" in q or "highest revenue month" in q:
            return (
                "SELECT strftime('%Y-%m', order_date) AS month, ROUND(SUM(total_amount), 2) AS monthly_revenue "
                "FROM orders WHERE LOWER(status) NOT IN ('cancelled', 'refunded') GROUP BY month ORDER BY monthly_revenue DESC LIMIT 1",
                ["orders"],
            )
        if (("monthly" in q and "revenue" in q) or "break it down by month" in q or "forecast" in q) and "orders" in sys_msg.lower():
            return (
                "SELECT strftime('%Y-%m', order_date) AS month, ROUND(SUM(total_amount), 2) AS monthly_revenue, "
                "COUNT(DISTINCT order_id) AS order_count FROM orders WHERE LOWER(status) NOT IN ('cancelled', 'refunded') "
                "AND order_date >= date((SELECT MAX(order_date) FROM orders), '-12 months') "
                "GROUP BY month ORDER BY month ASC",
                ["orders"],
            )
        if "placed orders this month" in q:
            return (
                "SELECT COUNT(DISTINCT customer_id) AS customers_this_month, COUNT(DISTINCT order_id) AS orders_this_month "
                "FROM orders WHERE strftime('%Y-%m', order_date) = (SELECT strftime('%Y-%m', MAX(order_date)) FROM orders) "
                "AND LOWER(status) NOT IN ('cancelled', 'refunded')",
                ["orders"],
            )
        if "not ordered in the last 90 days" in q or "inactive" in q:
            return (
                "SELECT c.customer_id, c.full_name, c.email, c.segment, MAX(o.order_date) AS last_order_date "
                "FROM customers c LEFT JOIN orders o ON c.customer_id = o.customer_id "
                "AND LOWER(o.status) NOT IN ('cancelled', 'refunded') "
                "GROUP BY c.customer_id, c.full_name, c.email, c.segment "
                "HAVING last_order_date IS NULL OR last_order_date < date((SELECT MAX(order_date) FROM orders), '-90 days') "
                "ORDER BY last_order_date ASC LIMIT 50",
                ["customers", "orders"],
            )
        if "categor" in q and ("highest sales" in q or "compare" in q or "categories" in q):
            return (
                "SELECT p.category, ROUND(SUM(oi.line_total), 2) AS category_revenue, SUM(oi.quantity) AS units_sold "
                "FROM order_items oi JOIN products p ON oi.product_id = p.product_id "
                "JOIN orders o ON oi.order_id = o.order_id WHERE LOWER(o.status) NOT IN ('cancelled', 'refunded') "
                "GROUP BY p.category ORDER BY category_revenue DESC",
                ["order_items", "products", "orders"],
            )
        if "anomal" in q or "outlier" in q:
            return (
                "SELECT order_id, order_date, total_amount, sales_region FROM orders "
                "WHERE LOWER(status) NOT IN ('cancelled', 'refunded') ORDER BY order_date ASC LIMIT 300",
                ["orders"],
            )
        if "distribution of orders by status" in q or "orders by status" in q:
            return (
                "SELECT status, COUNT(*) AS order_count, ROUND(SUM(total_amount), 2) AS gross_amount "
                "FROM orders GROUP BY status ORDER BY order_count DESC",
                ["orders"],
            )
        if "payment method" in q:
            return (
                "SELECT payment_method, COUNT(*) AS tx_count, ROUND(SUM(amount), 2) AS total_amount "
                "FROM payments WHERE LOWER(payment_status) = 'completed' GROUP BY payment_method ORDER BY total_amount DESC",
                ["payments"],
            )
        if "top 10 customers" in q or "lifetime spend" in q:
            return (
                "SELECT c.customer_id, c.full_name, c.segment, ROUND(SUM(o.total_amount), 2) AS lifetime_spend "
                "FROM customers c JOIN orders o ON c.customer_id = o.customer_id "
                "WHERE LOWER(o.status) NOT IN ('cancelled', 'refunded') "
                "GROUP BY c.customer_id, c.full_name, c.segment ORDER BY lifetime_spend DESC LIMIT 10",
                ["customers", "orders"],
            )
        if "percentage of orders were cancelled" in q or ("cancelled" in q and "excluding cancelled" not in q):
            return (
                "SELECT ROUND(100.0 * SUM(CASE WHEN LOWER(status) = 'cancelled' THEN 1 ELSE 0 END) / COUNT(*), 2) AS cancellation_rate_pct, "
                "COUNT(*) AS total_orders FROM orders",
                ["orders"],
            )
        if "city" in q:
            return (
                "SELECT c.city, ROUND(SUM(o.total_amount), 2) AS city_revenue FROM customers c "
                "JOIN orders o ON c.customer_id = o.customer_id WHERE LOWER(o.status) NOT IN ('cancelled', 'refunded') "
                "GROUP BY c.city ORDER BY city_revenue DESC LIMIT 15",
                ["customers", "orders"],
            )
        if "daily" in q or "last 30 days" in q:
            return (
                "SELECT order_date, COUNT(*) AS orders_count, ROUND(SUM(total_amount), 2) AS daily_revenue "
                "FROM orders WHERE LOWER(status) NOT IN ('cancelled', 'refunded') "
                "AND order_date >= date((SELECT MAX(order_date) FROM orders), '-30 days') "
                "GROUP BY order_date ORDER BY order_date ASC",
                ["orders"],
            )
        if "highest average quantity" in q:
            return (
                "SELECT p.product_name, ROUND(AVG(oi.quantity), 2) AS avg_qty FROM order_items oi "
                "JOIN products p ON oi.product_id = p.product_id GROUP BY p.product_id, p.product_name "
                "ORDER BY avg_qty DESC LIMIT 10",
                ["order_items", "products"],
            )
        if "repeat customers" in q or "one-time" in q:
            return (
                "SELECT CASE WHEN cnt >= 2 THEN 'Repeat' ELSE 'One-Time' END AS buyer_type, COUNT(*) AS customers_count "
                "FROM (SELECT customer_id, COUNT(DISTINCT order_id) AS cnt FROM orders "
                "WHERE LOWER(status) NOT IN ('cancelled', 'refunded') GROUP BY customer_id) GROUP BY buyer_type",
                ["orders"],
            )
        if "relationship" in q or "correlation" in q or "unit_price" in q or "price" in q:
            return (
                "SELECT p.product_name, p.unit_price, SUM(oi.quantity) AS units_sold "
                "FROM products p JOIN order_items oi ON p.product_id = oi.product_id "
                "GROUP BY p.product_id, p.product_name, p.unit_price",
                ["products", "order_items"],
            )
        if "country = 'atlantis'" in q or "zero" in q or "mars" in q:
            return (
                "SELECT customer_id, full_name FROM customers WHERE country = 'Mars_NoSuchCountry'",
                ["customers"],
            )
        if "sales_region" in q or "region" in q:
            return (
                "SELECT sales_region, ROUND(SUM(total_amount), 2) AS region_revenue, COUNT(*) AS order_count "
                "FROM orders WHERE LOWER(status) NOT IN ('cancelled', 'refunded') GROUP BY sales_region ORDER BY region_revenue DESC",
                ["orders"],
            )
        # Default: Total revenue
        return (
            "SELECT ROUND(SUM(total_amount), 2) AS total_revenue, COUNT(DISTINCT order_id) AS eligible_orders "
            "FROM orders WHERE LOWER(status) NOT IN ('cancelled', 'refunded')",
            ["orders"],
        )


@pytest.fixture
def isolated_settings(tmp_path: Path) -> Settings:
    """Create isolated Settings pointing storage & ChromaDB to pytest tmp_path."""
    return Settings(
        groq_api_key="gsk_test_placeholder_key_for_unit_tests",
        groq_model="openai/gpt-oss-20b",
        storage=StorageConfig(
            demo_db_path=str(tmp_path / "demo" / "demo_ecommerce.db"),
            uploads_dir=str(tmp_path / "uploads"),
            staged_dbs_dir=str(tmp_path / "uploads" / "staged_dbs"),
            checkpoint_db_path=str(tmp_path / "checkpoints.db"),
            history_db_path=str(tmp_path / "history.db"),
            registry_path=str(tmp_path / "datasources.json"),
        ),
    )


@pytest.fixture
def demo_manager(isolated_settings: Settings) -> DataSourceManager:
    return DataSourceManager(settings=isolated_settings)


@pytest.fixture
def rag_index(isolated_settings: Settings) -> SchemaRAGIndex:
    return SchemaRAGIndex(settings=isolated_settings, in_memory=True)


@pytest.fixture
def history_store(isolated_settings: Settings) -> HistoryStore:
    return HistoryStore(settings=isolated_settings)
