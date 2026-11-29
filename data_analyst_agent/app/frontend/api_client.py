"""
HTTP REST Client for the Streamlit Frontend.

Enforces strict separation between UI and Backend/Agent/DB layers:
Streamlit communicates exclusively through FastAPI endpoints.
"""

from __future__ import annotations

import os
from typing import Any

import httpx


class BackendAPIError(RuntimeError):
    """Raised when the FastAPI backend returns an error or is unreachable."""


class AnalystAPIClient:
    """Thin HTTP client wrapping all FastAPI backend endpoints."""

    def __init__(self, base_url: str | None = None, timeout: float = 60.0) -> None:
        self.base_url = (base_url or os.getenv("API_BASE_URL", "http://127.0.0.1:8000")).rstrip("/")
        self.timeout = timeout

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        url = f"{self.base_url}{path}"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.request(method, url, **kwargs)
        except httpx.RequestError as exc:
            raise BackendAPIError(
                f"Cannot reach FastAPI backend at {self.base_url}: {exc}"
            ) from exc

        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail", resp.text)
            except Exception:
                detail = resp.text
            raise BackendAPIError(f"API error ({resp.status_code}): {detail}")

        content_type = resp.headers.get("content-type", "")
        if "application/json" in content_type:
            return resp.json()
        return resp.content

    def health(self) -> dict[str, Any]:
        return self._request("GET", "/health")

    def get_settings(self) -> dict[str, Any]:
        return self._request("GET", "/settings")

    def list_sources(self) -> list[dict[str, Any]]:
        return self._request("GET", "/data-sources")

    def upload_file(self, filename: str, content: bytes, display_name: str | None = None) -> dict[str, Any]:
        files = {"file": (filename, content)}
        data = {"display_name": display_name} if display_name else {}
        return self._request("POST", "/data-sources/upload", files=files, data=data)

    def connect_database(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/data-sources/connect", json=payload)

    def remove_source(self, source_id: str) -> dict[str, Any]:
        return self._request("DELETE", f"/data-sources/{source_id}")

    def get_schema(self, source_id: str | None = None, refresh: bool = False) -> dict[str, Any]:
        params: dict[str, Any] = {"refresh": str(refresh).lower()}
        if source_id:
            params["source_id"] = source_id
        return self._request("GET", "/schema", params=params)

    def ask(
        self,
        question: str,
        source_id: str | None,
        session_id: str,
        preferred_chart: str = "auto",
        include_python_analysis: bool = True,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/ask",
            json={
                "question": question,
                "source_id": source_id,
                "session_id": session_id,
                "preferred_chart": preferred_chart,
                "include_python_analysis": include_python_analysis,
            },
        )

    def run_sql(self, sql: str, source_id: str | None = None, max_rows: int = 200) -> dict[str, Any]:
        return self._request(
            "POST",
            "/run-sql",
            json={"sql": sql, "source_id": source_id, "max_rows": max_rows},
        )

    def get_history(self, session_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": limit}
        if session_id:
            params["session_id"] = session_id
        return self._request("GET", "/history", params=params)

    def list_sessions(self) -> list[dict[str, Any]]:
        return self._request("GET", "/history/sessions")

    def clear_session(self, session_id: str) -> dict[str, Any]:
        return self._request("DELETE", f"/history/{session_id}")

    def render_chart(
        self,
        columns: list[str],
        rows: list[dict[str, Any]],
        chart_type: str,
        question: str = "",
        title: str = "",
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/charts/render",
            json={
                "columns": columns,
                "rows": rows,
                "chart_type": chart_type,
                "question": question,
                "title": title,
            },
        )

    def export_data(
        self,
        fmt: str,
        columns: list[str],
        rows: list[dict[str, Any]],
        filename_prefix: str = "analysis_results",
    ) -> bytes:
        return self._request(
            "POST",
            "/export",
            json={
                "format": fmt,
                "columns": columns,
                "rows": rows,
                "filename_prefix": filename_prefix,
            },
        )

    def get_glossary(self) -> list[dict[str, Any]]:
        res = self._request("GET", "/glossary")
        return res.get("terms", [])

    def update_glossary(self, terms: list[dict[str, Any]]) -> dict[str, Any]:
        return self._request("PUT", "/glossary", json={"terms": terms})
