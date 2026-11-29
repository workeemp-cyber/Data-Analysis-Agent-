"""
Isolated subprocess worker for Python/Pandas data analysis.

Invoked by `app/security/python_sandbox.py` with scrubbed environment variables
and restricted builtins.
"""

from __future__ import annotations

import contextlib
import io
import json
import math
import re
import statistics
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


def _json_safe(val: Any) -> Any:
    """Recursively convert NumPy/Pandas scalars and NaN/Inf values into JSON primitives."""
    if val is None:
        return None
    if isinstance(val, (bool, str, int)):
        return val
    if isinstance(val, float):
        if math.isnan(val) or math.isinf(val):
            return None
        return round(val, 6)
    if isinstance(val, (np.integer,)):
        return int(val)
    if isinstance(val, (np.floating,)):
        fval = float(val)
        return None if (math.isnan(fval) or math.isinf(fval)) else round(fval, 6)
    if isinstance(val, (np.bool_,)):
        return bool(val)
    if isinstance(val, (pd.Timestamp, datetime, date)):
        return val.isoformat()
    if isinstance(val, dict):
        return {str(k): _json_safe(v) for k, v in val.items()}
    if isinstance(val, (list, tuple)):
        return [_json_safe(v) for v in val]
    return str(val)


def main() -> None:
    """Execute user/LLM Pandas code under restricted builtins and write JSON results."""
    payload_path = Path(sys.argv[1])
    output_path = Path(sys.argv[2])
    payload = json.loads(payload_path.read_text(encoding="utf-8"))

    code: str = payload["code"]
    rows: list[dict[str, Any]] = payload.get("rows", [])
    allowed_imports = set(payload.get("allowed_imports", []))
    max_chars = int(payload.get("max_output_chars", 12000))

    df = pd.DataFrame(rows)

    def safe_import(name: str, globals=None, locals=None, fromlist=(), level=0):
        top = name.split(".")[0]
        if top not in allowed_imports:
            raise ImportError(f"Module '{name}' is blocked inside the sandbox.")
        return __import__(name, globals, locals, fromlist, level)

    safe_builtins = {
        "abs": abs,
        "all": all,
        "any": any,
        "bool": bool,
        "dict": dict,
        "enumerate": enumerate,
        "filter": filter,
        "float": float,
        "int": int,
        "isinstance": isinstance,
        "len": len,
        "list": list,
        "map": map,
        "max": max,
        "min": min,
        "pow": pow,
        "print": print,
        "range": range,
        "round": round,
        "set": set,
        "sorted": sorted,
        "str": str,
        "sum": sum,
        "tuple": tuple,
        "zip": zip,
        "Exception": Exception,
        "ValueError": ValueError,
        "KeyError": KeyError,
        "TypeError": TypeError,
        "__import__": safe_import,
    }

    namespace: dict[str, Any] = {
        "__builtins__": safe_builtins,
        "pd": pd,
        "np": np,
        "math": math,
        "statistics": statistics,
        "datetime": datetime,
        "date": date,
        "timedelta": timedelta,
        "json": json,
        "re": re,
        "df": df.copy(),
        "analysis_metrics": {},
        "summary_notes": [],
        "result_df": None,
    }

    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            exec(compile(code, "<sandbox>", "exec"), namespace, namespace)

        raw_metrics = namespace.get("analysis_metrics")
        metrics = _json_safe(raw_metrics) if isinstance(raw_metrics, dict) else {}

        raw_notes = namespace.get("summary_notes")
        notes = [str(x) for x in raw_notes] if isinstance(raw_notes, list) else []

        transformed_rows: list[dict[str, Any]] = []
        transformed_cols: list[str] = []
        res_df = namespace.get("result_df")
        if isinstance(res_df, pd.DataFrame) and not res_df.empty:
            limited = res_df.head(500).copy()
            transformed_cols = [str(c) for c in limited.columns]
            transformed_rows = [
                {str(k): _json_safe(v) for k, v in rec.items()}
                for rec in limited.to_dict(orient="records")
            ]

        out = {
            "success": True,
            "metrics": metrics,
            "summary_notes": notes,
            "transformed_rows": transformed_rows,
            "transformed_columns": transformed_cols,
            "stdout": buf.getvalue()[:max_chars],
            "error": None,
        }
    except Exception as exc:
        out = {
            "success": False,
            "metrics": {},
            "summary_notes": [],
            "transformed_rows": [],
            "transformed_columns": [],
            "stdout": buf.getvalue()[:max_chars],
            "error": f"{type(exc).__name__}: {exc}",
        }

    output_path.write_text(json.dumps(out), encoding="utf-8")


if __name__ == "__main__":
    main()
