"""Small SQLite boundary used by the PlantPulse prototype.

The service opens a fresh connection per operation. That keeps the prototype
safe across FastAPI tasks and makes persistence across process restarts
explicit, without introducing an ORM or a separate database server.
"""

from __future__ import annotations

import os
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator
from uuid import uuid4


DEFAULT_DB_PATH = (
    Path(os.getenv("PLANTPULSE_DB_PATH", ""))
    if os.getenv("PLANTPULSE_DB_PATH")
    else Path(__file__).resolve().parents[2] / "data" / "plantpulse.db"
)


class Database:
    """SQLite database wrapper for the prototype's durable records."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path is not None else DEFAULT_DB_PATH

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        with self.transaction() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS pending_work_orders (
                    pending_action_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    equipment_id TEXT NOT NULL,
                    production_line TEXT NOT NULL,
                    issue_description TEXT NOT NULL,
                    recommended_inspection TEXT NOT NULL,
                    priority TEXT NOT NULL CHECK (priority IN ('low', 'medium', 'high')),
                    supporting_document_ids TEXT NOT NULL,
                    state TEXT NOT NULL CHECK (state IN (
                        'PROPOSED', 'READBACK_IN_PROGRESS', 'AWAITING_CONFIRMATION',
                        'CONFIRMED', 'EXECUTING', 'EXECUTED', 'CANCELLED',
                        'EXPIRED', 'FAILED'
                    )),
                    proposal_version INTEGER NOT NULL DEFAULT 1,
                    readback_text TEXT,
                    readback_started_at TEXT,
                    readback_completed_at TEXT,
                    readback_completion_token TEXT,
                    confirmation_text TEXT,
                    confirmation_timestamp TEXT,
                    expires_at TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    executed_work_order_id INTEGER,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS work_orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    work_order_number TEXT NOT NULL UNIQUE,
                    equipment_id TEXT NOT NULL,
                    production_line TEXT NOT NULL,
                    issue_description TEXT NOT NULL,
                    recommended_inspection TEXT NOT NULL,
                    priority TEXT NOT NULL CHECK (priority IN ('low', 'medium', 'high')),
                    status TEXT NOT NULL CHECK (status IN ('OPEN', 'CANCELLED', 'COMPLETED')),
                    source_document_ids TEXT NOT NULL,
                    confirmation_timestamp TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE
                );

                CREATE INDEX IF NOT EXISTS idx_pending_session
                    ON pending_work_orders (session_id, state);
                CREATE INDEX IF NOT EXISTS idx_work_orders_created
                    ON work_orders (created_at);

                CREATE TABLE IF NOT EXISTS retrieval_audits (
                    retrieval_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    query TEXT NOT NULL,
                    equipment_id TEXT NOT NULL,
                    production_line TEXT NOT NULL,
                    retrieval_provider TEXT,
                    retrieval_mode TEXT NOT NULL,
                    grounding_status TEXT NOT NULL,
                    document_ids TEXT NOT NULL,
                    results_json TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    completed_at TEXT NOT NULL,
                    duration_ms REAL NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_retrieval_session
                    ON retrieval_audits (session_id, completed_at);

                CREATE TABLE IF NOT EXISTS session_metrics (
                    metric_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    recorded_at TEXT NOT NULL,
                    first_audio_ms REAL,
                    retrieval_ms REAL,
                    readback_ms REAL,
                    confirmation_to_work_order_ms REAL,
                    total_task_ms REAL,
                    citation_correctness REAL,
                    task_success INTEGER NOT NULL CHECK (task_success IN (0, 1)),
                    confirmation_safety TEXT,
                    speech_recognition_observation TEXT,
                    background_noise_condition TEXT,
                    estimated_cost_usd REAL,
                    notes TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_metrics_session
                    ON session_metrics (session_id, recorded_at);

                CREATE TABLE IF NOT EXISTS session_utterances (
                    utterance_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    text TEXT NOT NULL,
                    captured_at TEXT NOT NULL,
                    client_turn_id TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_utterances_session
                    ON session_utterances (session_id, captured_at);
                """
            )
            columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(pending_work_orders)").fetchall()
            }
            if "readback_completion_token" not in columns:
                connection.execute(
                    "ALTER TABLE pending_work_orders ADD COLUMN readback_completion_token TEXT"
                )
            retrieval_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(retrieval_audits)").fetchall()
            }
            if "retrieval_provider" not in retrieval_columns:
                connection.execute(
                    "ALTER TABLE retrieval_audits ADD COLUMN retrieval_provider TEXT"
                )

    def fetch_one(self, query: str, parameters: tuple[object, ...] = ()) -> sqlite3.Row | None:
        connection = self._connect()
        try:
            return connection.execute(query, parameters).fetchone()
        finally:
            connection.close()

    def fetch_all(self, query: str, parameters: tuple[object, ...] = ()) -> list[sqlite3.Row]:
        connection = self._connect()
        try:
            return connection.execute(query, parameters).fetchall()
        finally:
            connection.close()

    def record_retrieval(
        self,
        *,
        retrieval_id: str,
        session_id: str,
        query: str,
        equipment_id: str,
        production_line: str,
        retrieval_provider: str,
        retrieval_mode: str,
        grounding_status: str,
        document_ids: list[str],
        results: list[dict[str, object]],
        started_at: str,
        completed_at: str,
        duration_ms: float,
    ) -> None:
        with self.transaction() as connection:
            connection.execute(
                """
                INSERT INTO retrieval_audits (
                    retrieval_id, session_id, query, equipment_id, production_line,
                    retrieval_provider, retrieval_mode, grounding_status,
                    document_ids, results_json,
                    started_at, completed_at, duration_ms
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    retrieval_id,
                    session_id,
                    query,
                    equipment_id,
                    production_line,
                    retrieval_provider,
                    retrieval_mode,
                    grounding_status,
                    json.dumps(document_ids, ensure_ascii=False),
                    json.dumps(results, ensure_ascii=False),
                    started_at,
                    completed_at,
                    duration_ms,
                ),
            )

    def retrievals_for_session(self, session_id: str, limit: int = 20) -> list[dict[str, object]]:
        rows = self.fetch_all(
            """
            SELECT * FROM retrieval_audits
            WHERE session_id = ?
            ORDER BY completed_at DESC
            LIMIT ?
            """,
            (session_id, limit),
        )
        results: list[dict[str, object]] = []
        for row in rows:
            item = dict(row)
            # Older historical audits predate the provider column. Derive only
            # the safe local label from their already-persisted local mode;
            # do not rewrite the historical record.
            if not item.get("retrieval_provider"):
                item["retrieval_provider"] = (
                    "LOCAL_SYNTHETIC"
                    if str(item.get("retrieval_mode", "")).startswith("LOCAL_")
                    or str(item.get("grounding_status", "")).startswith("LOCAL_")
                    else "UNKNOWN"
                )
            item["document_ids"] = json.loads(item["document_ids"])
            item["results"] = json.loads(item.pop("results_json"))
            results.append(item)
        return results

    def record_session_metrics(
        self,
        *,
        session_id: str,
        recorded_at: str,
        first_audio_ms: float | None,
        retrieval_ms: float | None,
        readback_ms: float | None,
        confirmation_to_work_order_ms: float | None,
        total_task_ms: float | None,
        citation_correctness: float | None,
        task_success: bool,
        confirmation_safety: str | None,
        speech_recognition_observation: str | None,
        background_noise_condition: str | None,
        estimated_cost_usd: float | None,
        notes: str | None,
    ) -> dict[str, object]:
        """Persist browser-observed metrics without inventing missing values."""

        metric_id = uuid4().hex
        with self.transaction() as connection:
            connection.execute(
                """
                INSERT INTO session_metrics (
                    metric_id, session_id, recorded_at, first_audio_ms, retrieval_ms,
                    readback_ms, confirmation_to_work_order_ms, total_task_ms,
                    citation_correctness, task_success, confirmation_safety,
                    speech_recognition_observation, background_noise_condition,
                    estimated_cost_usd, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    metric_id,
                    session_id,
                    recorded_at,
                    first_audio_ms,
                    retrieval_ms,
                    readback_ms,
                    confirmation_to_work_order_ms,
                    total_task_ms,
                    citation_correctness,
                    int(task_success),
                    confirmation_safety,
                    speech_recognition_observation,
                    background_noise_condition,
                    estimated_cost_usd,
                    notes,
                ),
            )
        row = self.fetch_one("SELECT * FROM session_metrics WHERE metric_id = ?", (metric_id,))
        return dict(row) if row else {"metric_id": metric_id}

    def metrics_for_session(self, session_id: str, limit: int = 20) -> list[dict[str, object]]:
        rows = self.fetch_all(
            """
            SELECT * FROM session_metrics
            WHERE session_id = ?
            ORDER BY recorded_at DESC
            LIMIT ?
            """,
            (session_id, limit),
        )
        return [dict(row) for row in rows]

    def record_user_utterance(
        self,
        *,
        session_id: str,
        text: str,
        captured_at: str,
        client_turn_id: str | None = None,
    ) -> dict[str, object]:
        """Record a finalized user utterance for confirmation provenance."""

        if not session_id.strip() or not text.strip():
            raise ValueError("session_id and text are required")
        utterance_id = uuid4().hex
        with self.transaction() as connection:
            connection.execute(
                """
                INSERT INTO session_utterances (
                    utterance_id, session_id, text, captured_at, client_turn_id
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (utterance_id, session_id, text.strip(), captured_at, client_turn_id),
            )
        row = self.fetch_one(
            "SELECT * FROM session_utterances WHERE utterance_id = ?",
            (utterance_id,),
        )
        return dict(row) if row else {"utterance_id": utterance_id}

    def latest_user_utterance(
        self,
        *,
        session_id: str,
        after_captured_at: str | None = None,
    ) -> dict[str, object] | None:
        query = "SELECT * FROM session_utterances WHERE session_id = ?"
        parameters: list[object] = [session_id]
        if after_captured_at is not None:
            query += " AND captured_at > ?"
            parameters.append(after_captured_at)
        query += " ORDER BY captured_at DESC, rowid DESC LIMIT 1"
        row = self.fetch_one(query, tuple(parameters))
        return dict(row) if row else None
