"""
Session-Scoped Conversation & Analysis History Persistence (SQLite).

Guarantees:
- Sessions are isolated by `session_id`.
- Supports listing sessions, listing questions within a session, clearing a session,
  starting a fresh session, and retrieving full prior responses for UI resumption.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.models.schemas import AskResponse, HistoryEntry
from app.utils.config import Settings, get_settings


class HistoryStore:
    """SQLite persistence for session-isolated analysis history."""

    def __init__(self, db_path: Path | None = None, settings: Settings | None = None) -> None:
        cfg = settings or get_settings()
        self.db_path = db_path or cfg.resolve_path(cfg.storage.history_db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        """Open a SQLite connection configured to return dict-like Row objects."""
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        """Create the history table and session lookup index on first startup."""
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS analysis_history (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    is_demo_data INTEGER NOT NULL DEFAULT 0,
                    question TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    generated_sql TEXT NOT NULL DEFAULT '',
                    row_count INTEGER NOT NULL DEFAULT 0,
                    chart_type TEXT NOT NULL DEFAULT 'none',
                    error TEXT,
                    response_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_history_session ON analysis_history(session_id, created_at)"
            )

    def save_response(self, response: AskResponse) -> HistoryEntry:
        """Persist a completed AskResponse (including full JSON payload for UI session resume)."""
        entry_id = response.request_id or uuid.uuid4().hex[:12]
        now = datetime.now(timezone.utc).isoformat()
        payload = response.model_dump()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO analysis_history (
                    id, session_id, source_id, source_name, is_demo_data,
                    question, answer, generated_sql, row_count, chart_type,
                    error, response_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry_id,
                    response.session_id,
                    response.source_id,
                    response.source_name,
                    1 if response.is_demo_data else 0,
                    response.question,
                    response.answer,
                    response.generated_sql,
                    response.row_count,
                    response.chart.chart_type.value,
                    response.error,
                    json.dumps(payload),
                    now,
                ),
            )
        return HistoryEntry(
            id=entry_id,
            session_id=response.session_id,
            source_id=response.source_id,
            source_name=response.source_name,
            is_demo_data=response.is_demo_data,
            question=response.question,
            answer=response.answer,
            generated_sql=response.generated_sql,
            row_count=response.row_count,
            chart_type=response.chart.chart_type.value,
            error=response.error,
            created_at=now,
            response_payload=payload,
        )

    def get_history(self, session_id: str | None = None, limit: int = 50) -> list[HistoryEntry]:
        """Fetch newest-first query history globally or filtered to one session_id."""
        with self._connect() as conn:
            if session_id:
                rows = conn.execute(
                    "SELECT * FROM analysis_history WHERE session_id = ? ORDER BY created_at DESC LIMIT ?",
                    (session_id, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM analysis_history ORDER BY created_at DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
        entries: list[HistoryEntry] = []
        for r in rows:
            entries.append(
                HistoryEntry(
                    id=r["id"],
                    session_id=r["session_id"],
                    source_id=r["source_id"],
                    source_name=r["source_name"],
                    is_demo_data=bool(r["is_demo_data"]),
                    question=r["question"],
                    answer=r["answer"],
                    generated_sql=r["generated_sql"],
                    row_count=int(r["row_count"]),
                    chart_type=r["chart_type"],
                    error=r["error"],
                    created_at=r["created_at"],
                    response_payload=json.loads(r["response_json"]),
                )
            )
        return entries

    def get_recent_turns_for_context(self, session_id: str, max_turns: int = 4) -> list[dict[str, str]]:
        """Return chronological recent Q/A/SQL pairs for follow-up resolution."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT question, generated_sql, answer
                FROM analysis_history
                WHERE session_id = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (session_id, int(max_turns)),
            ).fetchall()
        # Query returns newest-first for LIMIT, so reverse back into chronological order
        turns = [
            {
                "question": r["question"],
                "sql": r["generated_sql"],
                "answer": r["answer"][:400],
            }
            for r in reversed(rows)
        ]
        return turns

    def list_sessions(self) -> list[dict[str, Any]]:
        """List saved chat sessions with turn counts and most recent dataset used."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT session_id,
                       COUNT(*) AS message_count,
                       MAX(created_at) AS last_active,
                       MAX(source_name) AS last_source_name
                FROM analysis_history
                GROUP BY session_id
                ORDER BY last_active DESC
                """
            ).fetchall()
        return [dict(r) for r in rows]

    def clear_session(self, session_id: str) -> int:
        """Delete all saved turns belonging to a given session_id."""
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM analysis_history WHERE session_id = ?",
                (session_id,),
            )
            return int(cur.rowcount)


_history_store: HistoryStore | None = None


def get_history_store() -> HistoryStore:
    """Return the singleton HistoryStore instance."""
    global _history_store
    if _history_store is None:
        _history_store = HistoryStore()
    return _history_store
