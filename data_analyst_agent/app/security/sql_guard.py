"""
Strict Read-Only SQL Validator using SQLGlot AST inspection + keyword safeguards.

Guarantees:
1. Only single SELECT / WITH ... SELECT statements are permitted.
2. Multiple statements (even after comments or strings) are rejected.
3. All DDL/DML/admin statements (INSERT, UPDATE, DELETE, DROP, ALTER, CREATE,
   TRUNCATE, REPLACE, ATTACH, DETACH, PRAGMA, GRANT, REVOKE, EXEC, MERGE, CALL,
   VACUUM, INTO OUTFILE, etc.) are blocked regardless of casing or obfuscation.
4. Enforces a maximum row limit (LIMIT injection when omitted or excessive).
"""

from __future__ import annotations

import re

import sqlglot
from sqlglot import exp

from app.models.schemas import SQLValidationResult
from app.utils.config import Settings, get_settings
from app.utils.helpers import strip_markdown_fences


_FORBIDDEN_EXPRESSION_TYPES: tuple[type[exp.Expression], ...] = tuple(
    cls
    for name in (
        "Insert",
        "Update",
        "Delete",
        "Drop",
        "Alter",
        "Create",
        "Command",
        "Transaction",
        "Commit",
        "Rollback",
        "Merge",
        "TruncateTable",
        "Pragma",
        "Attach",
        "Detach",
        "Grant",
        "Revoke",
        "Execute",
        "Call",
        "Into",
        "LoadData",
        "Copy",
        "Set",
        "Use",
    )
    if (cls := getattr(exp, name, None)) is not None
)

_BLOCKED_FUNCTION_NAMES = {
    "sleep",
    "benchmark",
    "pg_sleep",
    "load_extension",
    "sqlite_load_extension",
    "xp_cmdshell",
    "utl_http",
}

_STRING_LITERAL_PATTERN = re.compile(r"'(?:''|[^'])*'|\"(?:\"\"|[^\"])*\"")
_COMMENT_PATTERN = re.compile(r"--[^\n]*|/\*[\s\S]*?\*/")


def _strip_comments_and_strings(sql: str) -> str:
    """Remove SQL comments and quoted string literals for safe keyword scanning."""
    no_comments = _COMMENT_PATTERN.sub(" ", sql)
    return _STRING_LITERAL_PATTERN.sub(" '' ", no_comments)


def _map_sqlglot_dialect(dialect: str) -> str:
    """Map SQLAlchemy dialect names to SQLGlot parser dialects."""
    d = dialect.lower()
    if "postgres" in d:
        return "postgres"
    if "mysql" in d:
        return "mysql"
    return "sqlite"


def _check_ast_safety(stmt: exp.Expression) -> SQLValidationResult | None:
    """Walk the full SQL AST and reject any nested write operation or unsafe function."""
    for node in stmt.walk():
        if _FORBIDDEN_EXPRESSION_TYPES and isinstance(node, _FORBIDDEN_EXPRESSION_TYPES):
            return SQLValidationResult(
                is_valid=False,
                reason=f"Forbidden SQL operation detected in query AST: {type(node).__name__}",
                blocked_tokens=[type(node).__name__.upper()],
            )
        fn_name = ""
        if isinstance(node, exp.Anonymous):
            fn_name = (node.name or "").lower()
        elif isinstance(node, exp.Func) and hasattr(node, "sql_name"):
            fn_name = node.sql_name().lower()
        if fn_name in _BLOCKED_FUNCTION_NAMES:
            return SQLValidationResult(
                is_valid=False,
                reason=f"Unsafe SQL function blocked: {fn_name}",
                blocked_tokens=[fn_name],
            )
    return None


def _enforce_row_limit(stmt: exp.Expression, cleaned_sql: str, sg_dialect: str, limit_cap: int) -> str:
    """Ensure every query has a LIMIT <= limit_cap so huge tables cannot exhaust memory."""
    existing_limit = stmt.args.get("limit")
    if existing_limit is None:
        return f"{cleaned_sql}\nLIMIT {int(limit_cap)}"
    try:
        limit_expr = existing_limit.expression
        if isinstance(limit_expr, exp.Literal) and limit_expr.is_int and int(limit_expr.this) > limit_cap:
            stmt.set("limit", exp.Limit(expression=exp.Literal.number(limit_cap)))
            return stmt.sql(dialect=sg_dialect)
    except Exception:
        pass
    return cleaned_sql


def validate_sql(
    sql: str,
    dialect: str = "sqlite",
    max_rows: int | None = None,
    settings: Settings | None = None,
) -> SQLValidationResult:
    """
    Validate a SQL string for strict read-only safety.
    Returns SQLValidationResult with normalized_sql (including safe LIMIT) when valid.
    """
    cfg = settings or get_settings()
    limit_cap = max_rows or cfg.sql_security.max_rows

    if not sql or not sql.strip():
        return SQLValidationResult(is_valid=False, reason="SQL query is empty.")

    cleaned = strip_markdown_fences(sql)
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].strip()
    if not cleaned:
        return SQLValidationResult(is_valid=False, reason="SQL query is empty after trimming.")

    # Reject stacked statements (any extra semicolon outside comments or string literals)
    stripped = _strip_comments_and_strings(cleaned)
    if ";" in stripped:
        return SQLValidationResult(
            is_valid=False,
            reason="Multiple SQL statements are not allowed (unexpected semicolon).",
            blocked_tokens=[";"],
        )

    blocked_hits = [
        kw.upper()
        for kw in cfg.sql_security.blocked_keywords
        if re.search(rf"\b{re.escape(kw)}\b", stripped, re.IGNORECASE)
    ]
    if blocked_hits:
        unique_hits = sorted(set(blocked_hits))
        return SQLValidationResult(
            is_valid=False,
            reason=f"Unsafe or write SQL keyword(s) blocked: {', '.join(unique_hits)}",
            blocked_tokens=unique_hits,
        )

    sg_dialect = _map_sqlglot_dialect(dialect)
    try:
        parsed_list = [stmt for stmt in sqlglot.parse(cleaned, read=sg_dialect) if stmt is not None]
    except Exception as exc:
        return SQLValidationResult(is_valid=False, reason=f"SQL syntax parse error: {exc}")

    if len(parsed_list) != 1:
        return SQLValidationResult(is_valid=False, reason="Exactly one SELECT SQL statement is required.")

    stmt = parsed_list[0]
    allowed_roots = tuple(
        cls
        for cls in (exp.Select, exp.Union, exp.Subquery, getattr(exp, "Intersect", None), getattr(exp, "Except", None))
        if cls is not None
    )
    if not isinstance(stmt, allowed_roots):
        return SQLValidationResult(
            is_valid=False,
            reason=f"Only read-only SELECT queries are permitted (got {type(stmt).__name__}).",
            statement_type=type(stmt).__name__.upper(),
        )

    ast_rejection = _check_ast_safety(stmt)
    if ast_rejection is not None:
        return ast_rejection

    return SQLValidationResult(
        is_valid=True,
        normalized_sql=_enforce_row_limit(stmt, cleaned, sg_dialect, limit_cap),
        reason="Validated as a single read-only SELECT statement.",
        statement_type="SELECT",
    )
