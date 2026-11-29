"""
AST-based Python Code Safety Validator & Isolated Subprocess Sandbox Runner.

Prevents untrusted LLM-generated Python code from accessing the filesystem,
network, environment secrets, or dangerous reflection APIs.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from app.models.schemas import PythonAnalysisResult
from app.utils.config import Settings, get_settings

_FORBIDDEN_CALLS = {
    "eval",
    "exec",
    "compile",
    "__import__",
    "open",
    "input",
    "breakpoint",
    "getattr",
    "setattr",
    "delattr",
    "globals",
    "locals",
    "vars",
    "dir",
    "memoryview",
}

_FORBIDDEN_ATTRS = {
    "__class__",
    "__bases__",
    "__mro__",
    "__subclasses__",
    "__globals__",
    "__code__",
    "__builtins__",
    "__import__",
    "__dict__",
    "__init__",
    "__reduce__",
    "__getattribute__",
    "to_csv",
    "to_excel",
    "to_sql",
    "to_pickle",
    "read_csv",
    "read_excel",
    "read_sql",
    "read_json",
    "read_parquet",
}


def validate_python_code(code: str, allowed_imports: list[str] | None = None) -> tuple[bool, str]:
    """Perform static AST validation before executing generated Python analysis code."""
    if not code or not code.strip():
        return False, "Python code is empty."

    allowed = set(
        allowed_imports
        or ["pandas", "numpy", "math", "statistics", "datetime", "json", "re", "collections"]
    )

    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return False, f"Python syntax error: {exc}"

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top_pkg = alias.name.split(".")[0]
                if top_pkg not in allowed:
                    return False, f"Import '{alias.name}' is not allowed in the sandbox."
        elif isinstance(node, ast.ImportFrom):
            mod = (node.module or "").split(".")[0]
            if mod not in allowed:
                return False, f"Import from '{node.module}' is not allowed in the sandbox."
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in _FORBIDDEN_CALLS:
                return False, f"Forbidden built-in call '{node.func.id}()' blocked by sandbox."
            if isinstance(node.func, ast.Attribute) and node.func.attr in _FORBIDDEN_ATTRS:
                return False, f"Forbidden method/attribute '{node.func.attr}' blocked by sandbox."
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__") or node.attr in _FORBIDDEN_ATTRS:
                return False, f"Access to restricted attribute '{node.attr}' is blocked by sandbox."
        elif isinstance(node, ast.Name):
            if node.id in {"__builtins__", "__loader__", "__spec__"}:
                return False, f"Access to restricted identifier '{node.id}' is blocked."

    return True, "Validated safe Python code."


def run_in_python_sandbox(
    code: str,
    rows: list[dict[str, Any]],
    purpose: str = "",
    settings: Settings | None = None,
) -> PythonAnalysisResult:
    """
    Validate and execute Pandas/NumPy code in an isolated Python subprocess
    with stripped environment variables and a strict timeout.
    """
    cfg = settings or get_settings()
    is_safe, reason = validate_python_code(code, cfg.python_sandbox.allowed_imports)
    if not is_safe:
        return PythonAnalysisResult(
            executed=False,
            success=False,
            code=code,
            purpose=purpose,
            error=f"Python Sandbox Security Rejected Code: {reason}",
        )

    worker_path = Path(__file__).resolve().with_name("sandbox_worker.py")
    timeout_sec = int(cfg.python_sandbox.timeout_seconds)
    max_chars = int(cfg.python_sandbox.max_output_chars)

    start = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="rise_py_sandbox_") as tmpdir:
        tmp_path = Path(tmpdir)
        payload_file = tmp_path / "payload.json"
        output_file = tmp_path / "result.json"
        payload_file.write_text(
            json.dumps(
                {
                    "code": code,
                    "rows": rows,
                    "allowed_imports": cfg.python_sandbox.allowed_imports,
                    "max_output_chars": max_chars,
                }
            ),
            encoding="utf-8",
        )

        # Strip sensitive environment variables (API keys, DB DSNs) from subprocess
        safe_env = {
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        for key in ("SYSTEMROOT", "PATH", "TEMP", "TMP", "WINDIR"):
            if key in os.environ:
                safe_env[key] = os.environ[key]

        try:
            proc = subprocess.run(
                [sys.executable, str(worker_path), str(payload_file), str(output_file)],
                cwd=tmpdir,
                env=safe_env,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
            )
        except subprocess.TimeoutExpired:
            elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
            return PythonAnalysisResult(
                executed=True,
                success=False,
                code=code,
                purpose=purpose,
                error=f"Python sandbox execution timed out after {timeout_sec}s.",
                execution_ms=elapsed_ms,
            )

        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        if not output_file.exists():
            err_msg = (proc.stderr or proc.stdout or "Sandbox worker exited unexpectedly.").strip()
            return PythonAnalysisResult(
                executed=True,
                success=False,
                code=code,
                purpose=purpose,
                error=err_msg[:1500],
                execution_ms=elapsed_ms,
            )

        res_data = json.loads(output_file.read_text(encoding="utf-8"))
        return PythonAnalysisResult(
            executed=True,
            success=bool(res_data.get("success", False)),
            code=code,
            purpose=purpose,
            metrics=res_data.get("metrics") or {},
            summary_notes=res_data.get("summary_notes") or [],
            transformed_rows=res_data.get("transformed_rows") or [],
            transformed_columns=res_data.get("transformed_columns") or [],
            stdout=str(res_data.get("stdout", ""))[:max_chars],
            error=res_data.get("error"),
            execution_ms=elapsed_ms,
        )
