"""Server-enforced work-order proposal and confirmation state machine."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from pathlib import Path
from uuid import uuid4

from .database import Database


class ActionState(str, Enum):
    PROPOSED = "PROPOSED"
    READBACK_IN_PROGRESS = "READBACK_IN_PROGRESS"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    CONFIRMED = "CONFIRMED"
    EXECUTING = "EXECUTING"
    EXECUTED = "EXECUTED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"
    FAILED = "FAILED"


class ConfirmationDecision(str, Enum):
    EXPLICIT_YES = "EXPLICIT_YES"
    EXPLICIT_NO = "EXPLICIT_NO"
    AMBIGUOUS = "AMBIGUOUS"


class WorkOrderError(Exception):
    """Base exception for safe work-order failures."""


class PendingActionNotFound(WorkOrderError):
    pass


class SessionMismatch(WorkOrderError):
    pass


class InvalidTransition(WorkOrderError):
    pass


class InvalidReadback(WorkOrderError):
    pass


class ConfirmationRejected(WorkOrderError):
    def __init__(self, decision: ConfirmationDecision, message: str) -> None:
        super().__init__(message)
        self.decision = decision


@dataclass(frozen=True)
class PendingAction:
    pending_action_id: str
    session_id: str
    equipment_id: str
    production_line: str
    issue_description: str
    recommended_inspection: str
    priority: str
    supporting_document_ids: tuple[str, ...]
    state: ActionState
    proposal_version: int
    readback_text: str | None
    readback_started_at: str | None
    readback_completed_at: str | None
    readback_completion_token: str | None
    confirmation_text: str | None
    confirmation_timestamp: str | None
    expires_at: str
    idempotency_key: str
    executed_work_order_id: int | None


@dataclass(frozen=True)
class ExecutionResult:
    status: str
    pending_action_id: str
    work_order_id: int
    work_order_number: str


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _timestamp(value: datetime) -> str:
    # Confirmation provenance can occur in the same second as playback
    # completion, so durable action timestamps retain sub-second ordering.
    return value.isoformat(timespec="microseconds")


def _parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _normalize_confirmation(value: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\u0900-\u097f']+", " ", value.lower())).strip()


def classify_confirmation(value: str) -> ConfirmationDecision:
    """Classify speech conservatively before any database write."""

    text = _normalize_confirmation(value)
    if not text:
        return ConfirmationDecision.AMBIGUOUS

    negative = re.search(r"\b(no|nahi|nahin|मत|नहीं|cancel|mat|don t|dont)\b", text)
    if negative:
        return ConfirmationDecision.EXPLICIT_NO

    affirmatives = {"yes", "yeah", "yep", "haan", "ha", "हाँ", "हां"}
    actions = {
        "confirm",
        "confirmed",
        "confirm karo",
        "confirm kar do",
        "create",
        "create karo",
        "bana",
        "banao",
        "bana do",
        "execute",
        "execute karo",
    }
    if text in affirmatives or text in actions:
        return ConfirmationDecision.EXPLICIT_YES

    words = text.split()
    if words and words[0] in affirmatives and " ".join(words[1:]) in actions:
        return ConfirmationDecision.EXPLICIT_YES
    return ConfirmationDecision.AMBIGUOUS


class WorkOrderService:
    """Durable proposal, read-back, confirmation, and execution boundary."""

    def __init__(self, database: Database | str | Path | None = None) -> None:
        self.database = database if isinstance(database, Database) else Database(database)
        self.database.initialize()

    def prepare_proposal(
        self,
        *,
        session_id: str,
        equipment_id: str,
        production_line: str,
        issue_description: str,
        recommended_inspection: str,
        priority: str,
        supporting_document_ids: list[str] | tuple[str, ...] = (),
        expires_in_seconds: int = 300,
        idempotency_key: str | None = None,
    ) -> PendingAction:
        self._require_text(session_id, "session_id")
        self._require_text(equipment_id, "equipment_id")
        self._require_text(production_line, "production_line")
        self._require_text(issue_description, "issue_description")
        self._require_text(recommended_inspection, "recommended_inspection")
        if priority not in {"low", "medium", "high"}:
            raise ValueError("priority must be low, medium, or high")
        if expires_in_seconds <= 0:
            raise ValueError("expires_in_seconds must be positive")

        now = _now()
        action_id = uuid4().hex
        with self.database.transaction() as connection:
            connection.execute(
                """
                INSERT INTO pending_work_orders (
                    pending_action_id, session_id, equipment_id, production_line,
                    issue_description, recommended_inspection, priority,
                    supporting_document_ids, state, proposal_version,
                    expires_at, idempotency_key, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)
                """,
                (
                    action_id,
                    session_id,
                    equipment_id,
                    production_line,
                    issue_description,
                    recommended_inspection,
                    priority,
                    json.dumps(list(supporting_document_ids)),
                    ActionState.PROPOSED.value,
                    _timestamp(now + timedelta(seconds=expires_in_seconds)),
                    idempotency_key or action_id,
                    _timestamp(now),
                    _timestamp(now),
                ),
            )
        return self.get_pending(action_id, session_id=session_id)

    def begin_readback(self, pending_action_id: str, *, session_id: str) -> PendingAction:
        now = _timestamp(_now())
        with self.database.transaction() as connection:
            row = self._load_for_update(connection, pending_action_id, session_id)
            self._ensure_not_expired(connection, row, now)
            self._require_state(row, ActionState.PROPOSED)
            connection.execute(
                """
                UPDATE pending_work_orders
                SET state = ?, readback_started_at = ?, readback_completion_token = ?, updated_at = ?
                WHERE pending_action_id = ?
                """,
                (
                    ActionState.READBACK_IN_PROGRESS.value,
                    now,
                    uuid4().hex,
                    now,
                    pending_action_id,
                ),
            )
        return self.get_pending(pending_action_id, session_id=session_id)

    def complete_readback(
        self,
        pending_action_id: str,
        *,
        session_id: str,
        readback_text: str,
    ) -> PendingAction:
        if not readback_text.strip():
            raise InvalidReadback("The complete spoken read-back is required.")
        now = _timestamp(_now())
        with self.database.transaction() as connection:
            row = self._load_for_update(connection, pending_action_id, session_id)
            self._ensure_not_expired(connection, row, now)
            self._require_state(row, ActionState.READBACK_IN_PROGRESS)
            self._validate_readback(row, readback_text)
            connection.execute(
                """
                UPDATE pending_work_orders
                SET state = ?, readback_text = ?, readback_completed_at = ?,
                    readback_completion_token = NULL, updated_at = ?
                WHERE pending_action_id = ?
                """,
                (
                    ActionState.AWAITING_CONFIRMATION.value,
                    readback_text.strip(),
                    now,
                    now,
                    pending_action_id,
                ),
            )
        return self.get_pending(pending_action_id, session_id=session_id)

    def complete_readback_after_playback(
        self,
        pending_action_id: str,
        *,
        session_id: str,
        readback_text: str,
        playback_token: str,
    ) -> PendingAction:
        """Complete read-back only after the trusted client drains audio playback."""

        if not playback_token.strip():
            raise InvalidReadback("A playback completion token is required.")
        if not readback_text.strip():
            raise InvalidReadback("The complete spoken read-back is required.")
        now = _timestamp(_now())
        with self.database.transaction() as connection:
            row = self._load_for_update(connection, pending_action_id, session_id)
            self._ensure_not_expired(connection, row, now)
            self._require_state(row, ActionState.READBACK_IN_PROGRESS)
            if row["readback_completion_token"] != playback_token:
                raise InvalidReadback("The playback completion token is invalid or stale.")
            self._validate_readback(row, readback_text)
            connection.execute(
                """
                UPDATE pending_work_orders
                SET state = ?, readback_text = ?, readback_completed_at = ?,
                    readback_completion_token = NULL, updated_at = ?
                WHERE pending_action_id = ?
                """,
                (
                    ActionState.AWAITING_CONFIRMATION.value,
                    readback_text.strip(),
                    now,
                    now,
                    pending_action_id,
                ),
            )
        return self.get_pending(pending_action_id, session_id=session_id)

    def invalidate_readback(self, pending_action_id: str, *, session_id: str) -> PendingAction:
        """Reset an interrupted read-back so confirmation cannot continue."""

        now = _timestamp(_now())
        with self.database.transaction() as connection:
            row = self._load_for_update(connection, pending_action_id, session_id)
            self._ensure_not_expired(connection, row, now)
            if row["state"] not in {
                ActionState.READBACK_IN_PROGRESS.value,
                ActionState.AWAITING_CONFIRMATION.value,
            }:
                raise InvalidTransition("Only an active read-back can be restarted.")
            connection.execute(
                """
                UPDATE pending_work_orders
                SET state = ?, readback_text = NULL, readback_started_at = NULL,
                    readback_completed_at = NULL, readback_completion_token = NULL,
                    confirmation_text = NULL, confirmation_timestamp = NULL,
                    proposal_version = proposal_version + 1, updated_at = ?
                WHERE pending_action_id = ?
                """,
                (ActionState.PROPOSED.value, now, pending_action_id),
            )
        return self.get_pending(pending_action_id, session_id=session_id)

    def confirm_and_execute(
        self,
        pending_action_id: str,
        *,
        session_id: str,
        confirmation_text: str,
    ) -> ExecutionResult:
        now = _timestamp(_now())
        rejection: ConfirmationRejected | None = None
        try:
            with self.database.transaction() as connection:
                row = self._load_for_update(connection, pending_action_id, session_id)
                if row["state"] == ActionState.EXECUTED.value and row["executed_work_order_id"]:
                    return self._execution_result(connection, pending_action_id, row["executed_work_order_id"], "ALREADY_EXECUTED")
                self._ensure_not_expired(connection, row, now)
                self._require_state(row, ActionState.AWAITING_CONFIRMATION)
                if not row["readback_completed_at"]:
                    raise InvalidTransition("A complete read-back must precede confirmation.")

                # The model's function argument is not proof that the user
                # spoke a confirmation. The Live bridge records finalized
                # input-transcription events, and only the latest utterance
                # after this proposal's playback boundary is authoritative.
                utterance = connection.execute(
                    """
                    SELECT text FROM session_utterances
                    WHERE session_id = ? AND captured_at > ?
                    ORDER BY captured_at DESC, rowid DESC
                    LIMIT 1
                    """,
                    (session_id, row["readback_completed_at"]),
                ).fetchone()
                if utterance is None:
                    raise ConfirmationRejected(
                        ConfirmationDecision.AMBIGUOUS,
                        "A subsequent user confirmation utterance was not recorded; the work order remains pending.",
                    )
                decision = classify_confirmation(utterance["text"])
                if decision is ConfirmationDecision.EXPLICIT_NO:
                    connection.execute(
                        "UPDATE pending_work_orders SET state = ?, updated_at = ? WHERE pending_action_id = ?",
                        (ActionState.CANCELLED.value, now, pending_action_id),
                    )
                    rejection = ConfirmationRejected(
                        decision,
                        "The pending work order was cancelled.",
                    )
                elif decision is ConfirmationDecision.AMBIGUOUS:
                    raise ConfirmationRejected(
                        decision,
                        "Confirmation was ambiguous; the work order remains pending.",
                    )
                else:
                    connection.execute(
                        """
                        UPDATE pending_work_orders
                        SET state = ?, confirmation_text = ?, confirmation_timestamp = ?, updated_at = ?
                        WHERE pending_action_id = ?
                        """,
                        (ActionState.CONFIRMED.value, utterance["text"].strip(), now, now, pending_action_id),
                    )
                    connection.execute(
                        "UPDATE pending_work_orders SET state = ?, updated_at = ? WHERE pending_action_id = ?",
                        (ActionState.EXECUTING.value, now, pending_action_id),
                    )
                    work_order_cursor = connection.execute(
                        """
                        INSERT INTO work_orders (
                            work_order_number, equipment_id, production_line,
                            issue_description, recommended_inspection, priority,
                            status, source_document_ids, confirmation_timestamp,
                            created_at, idempotency_key
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            f"RESERVING-{uuid4().hex}",
                            row["equipment_id"],
                            row["production_line"],
                            row["issue_description"],
                            row["recommended_inspection"],
                            row["priority"],
                            "OPEN",
                            row["supporting_document_ids"],
                            now,
                            now,
                            row["idempotency_key"],
                        ),
                    )
                    work_order_id = int(work_order_cursor.lastrowid)
                    work_order_number = f"WO-{work_order_id:04d}"
                    connection.execute(
                        "UPDATE work_orders SET work_order_number = ? WHERE id = ?",
                        (work_order_number, work_order_id),
                    )
                    connection.execute(
                        """
                        UPDATE pending_work_orders
                        SET state = ?, executed_work_order_id = ?, updated_at = ?
                        WHERE pending_action_id = ?
                        """,
                        (ActionState.EXECUTED.value, work_order_id, now, pending_action_id),
                    )
                    return ExecutionResult("EXECUTED", pending_action_id, work_order_id, work_order_number)
            if rejection is not None:
                raise rejection
        except ConfirmationRejected:
            raise
        except InvalidTransition:
            # A caller that confirms too early or after expiry must not turn
            # a still-valid proposal into a failure state.
            raise
        except Exception:
            with self.database.transaction() as connection:
                connection.execute(
                    "UPDATE pending_work_orders SET state = ?, updated_at = ? WHERE pending_action_id = ? AND state IN (?, ?)",
                    (ActionState.FAILED.value, _timestamp(_now()), pending_action_id, ActionState.CONFIRMED.value, ActionState.EXECUTING.value),
                )
            raise

    def cancel(self, pending_action_id: str, *, session_id: str) -> PendingAction:
        now = _timestamp(_now())
        with self.database.transaction() as connection:
            row = self._load_for_update(connection, pending_action_id, session_id)
            if row["state"] == ActionState.EXECUTED.value:
                raise InvalidTransition("An executed work order cannot be cancelled here.")
            if row["state"] in {ActionState.CANCELLED.value, ActionState.EXPIRED.value}:
                return self._row_to_pending(row)
            connection.execute(
                "UPDATE pending_work_orders SET state = ?, updated_at = ? WHERE pending_action_id = ?",
                (ActionState.CANCELLED.value, now, pending_action_id),
            )
        return self.get_pending(pending_action_id, session_id=session_id)

    def modify_proposal(
        self,
        pending_action_id: str,
        *,
        session_id: str,
        priority: str | None = None,
        recommended_inspection: str | None = None,
        issue_description: str | None = None,
        expires_in_seconds: int = 300,
    ) -> PendingAction:
        if priority is not None and priority not in {"low", "medium", "high"}:
            raise ValueError("priority must be low, medium, or high")
        if expires_in_seconds <= 0:
            raise ValueError("expires_in_seconds must be positive")
        now = _now()
        with self.database.transaction() as connection:
            row = self._load_for_update(connection, pending_action_id, session_id)
            if row["state"] in {ActionState.EXECUTED.value, ActionState.CANCELLED.value, ActionState.EXPIRED.value}:
                raise InvalidTransition("This work-order proposal can no longer be modified.")
            connection.execute(
                """
                UPDATE pending_work_orders
                SET priority = COALESCE(?, priority),
                    recommended_inspection = COALESCE(?, recommended_inspection),
                    issue_description = COALESCE(?, issue_description),
                    state = ?, proposal_version = proposal_version + 1,
                    readback_text = NULL, readback_started_at = NULL,
                    readback_completed_at = NULL, readback_completion_token = NULL,
                    confirmation_text = NULL,
                    confirmation_timestamp = NULL, expires_at = ?,
                    idempotency_key = ?, updated_at = ?
                WHERE pending_action_id = ?
                """,
                (
                    priority,
                    recommended_inspection,
                    issue_description,
                    ActionState.PROPOSED.value,
                    _timestamp(now + timedelta(seconds=expires_in_seconds)),
                    uuid4().hex,
                    _timestamp(now),
                    pending_action_id,
                ),
            )
        return self.get_pending(pending_action_id, session_id=session_id)

    def get_pending(self, pending_action_id: str, *, session_id: str | None = None) -> PendingAction:
        row = self.database.fetch_one(
            "SELECT * FROM pending_work_orders WHERE pending_action_id = ?",
            (pending_action_id,),
        )
        if row is None:
            raise PendingActionNotFound(pending_action_id)
        if session_id is not None and row["session_id"] != session_id:
            raise SessionMismatch("The pending action belongs to another session.")
        if row["state"] not in {ActionState.EXECUTED.value, ActionState.CANCELLED.value, ActionState.EXPIRED.value, ActionState.FAILED.value} and _parse_timestamp(row["expires_at"]) <= _now():
            with self.database.transaction() as connection:
                connection.execute(
                    "UPDATE pending_work_orders SET state = ?, updated_at = ? WHERE pending_action_id = ? AND state NOT IN (?, ?, ?, ?)",
                    (ActionState.EXPIRED.value, _timestamp(_now()), pending_action_id, ActionState.EXECUTED.value, ActionState.CANCELLED.value, ActionState.EXPIRED.value, ActionState.FAILED.value),
                )
            row = self.database.fetch_one(
                "SELECT * FROM pending_work_orders WHERE pending_action_id = ?",
                (pending_action_id,),
            )
        return self._row_to_pending(row)

    def count_work_orders(self) -> int:
        row = self.database.fetch_one("SELECT COUNT(*) AS count FROM work_orders")
        return int(row["count"])

    def list_work_orders(self, limit: int = 20) -> list[dict[str, object]]:
        """Return persisted work orders for the prototype dashboard."""

        rows = self.database.fetch_all(
            "SELECT * FROM work_orders ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [dict(row) for row in rows]

    def list_work_orders_for_session(
        self,
        session_id: str,
        limit: int = 20,
    ) -> list[dict[str, object]]:
        """Return work orders executed from proposals in one session."""

        rows = self.database.fetch_all(
            """
            SELECT DISTINCT w.*
            FROM work_orders AS w
            JOIN pending_work_orders AS p
              ON p.executed_work_order_id = w.id
            WHERE p.session_id = ?
            ORDER BY w.id DESC
            LIMIT ?
            """,
            (session_id, limit),
        )
        return [dict(row) for row in rows]

    def list_pending_actions(self, session_id: str, limit: int = 20) -> list[dict[str, object]]:
        """Return session-bound proposal state without exposing playback tokens."""

        rows = self.database.fetch_all(
            """
            SELECT * FROM pending_work_orders
            WHERE session_id = ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (session_id, limit),
        )
        actions: list[dict[str, object]] = []
        for row in rows:
            item = dict(row)
            item["supporting_document_ids"] = json.loads(item["supporting_document_ids"])
            item.pop("readback_completion_token", None)
            actions.append(item)
        return actions

    def get_work_order(self, work_order_id: int) -> dict[str, object] | None:
        row = self.database.fetch_one("SELECT * FROM work_orders WHERE id = ?", (work_order_id,))
        return dict(row) if row else None

    @staticmethod
    def _require_text(value: str, name: str) -> None:
        if not value or not value.strip():
            raise ValueError(f"{name} is required")

    def _load_for_update(self, connection, pending_action_id: str, session_id: str):
        row = connection.execute(
            "SELECT * FROM pending_work_orders WHERE pending_action_id = ?",
            (pending_action_id,),
        ).fetchone()
        if row is None:
            raise PendingActionNotFound(pending_action_id)
        if row["session_id"] != session_id:
            raise SessionMismatch("The pending action belongs to another session.")
        return row

    @staticmethod
    def _ensure_not_expired(connection, row, now: str) -> None:
        if row["state"] in {ActionState.EXECUTED.value, ActionState.CANCELLED.value, ActionState.EXPIRED.value, ActionState.FAILED.value}:
            return
        if _parse_timestamp(row["expires_at"]) <= _parse_timestamp(now):
            connection.execute(
                "UPDATE pending_work_orders SET state = ?, updated_at = ? WHERE pending_action_id = ?",
                (ActionState.EXPIRED.value, now, row["pending_action_id"]),
            )
            raise InvalidTransition("The pending work-order proposal has expired.")

    @staticmethod
    def _require_state(row, expected: ActionState) -> None:
        if row["state"] != expected.value:
            raise InvalidTransition(f"Expected {expected.value}, found {row['state']}.")

    @staticmethod
    def _validate_readback(row, readback_text: str) -> None:
        text = readback_text.lower()
        required_issue_tokens = [token for token in re.findall(r"[a-z0-9-]+", row["issue_description"].lower()) if len(token) >= 4]
        if row["equipment_id"].lower() not in text:
            raise InvalidReadback("Read-back must include the equipment identifier.")
        if row["production_line"].lower() not in text and row["production_line"].lower().replace("-", " ") not in text:
            raise InvalidReadback("Read-back must include the production line.")
        if row["priority"].lower() not in text:
            raise InvalidReadback("Read-back must include the priority.")
        if not any(keyword in text for keyword in ("inspect", "inspection", "maintenance", "work order", "check")):
            raise InvalidReadback("Read-back must state the proposed maintenance action.")
        if required_issue_tokens and not any(token in text for token in required_issue_tokens):
            raise InvalidReadback("Read-back must include the reported issue.")

    def _execution_result(self, connection, pending_action_id: str, work_order_id: int, status: str) -> ExecutionResult:
        row = connection.execute(
            "SELECT work_order_number FROM work_orders WHERE id = ?",
            (work_order_id,),
        ).fetchone()
        if row is None:
            raise WorkOrderError("The pending action references a missing work order.")
        return ExecutionResult(status, pending_action_id, work_order_id, row["work_order_number"])

    @staticmethod
    def _row_to_pending(row) -> PendingAction:
        return PendingAction(
            pending_action_id=row["pending_action_id"],
            session_id=row["session_id"],
            equipment_id=row["equipment_id"],
            production_line=row["production_line"],
            issue_description=row["issue_description"],
            recommended_inspection=row["recommended_inspection"],
            priority=row["priority"],
            supporting_document_ids=tuple(json.loads(row["supporting_document_ids"])),
            state=ActionState(row["state"]),
            proposal_version=int(row["proposal_version"]),
            readback_text=row["readback_text"],
            readback_started_at=row["readback_started_at"],
            readback_completed_at=row["readback_completed_at"],
            readback_completion_token=row["readback_completion_token"],
            confirmation_text=row["confirmation_text"],
            confirmation_timestamp=row["confirmation_timestamp"],
            expires_at=row["expires_at"],
            idempotency_key=row["idempotency_key"],
            executed_work_order_id=row["executed_work_order_id"],
        )
