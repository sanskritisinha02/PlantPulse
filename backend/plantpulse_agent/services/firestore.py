"""Firestore-backed persistence for the Cloud Run prototype.

The local prototype continues to use :mod:`database` and SQLite.  This module
is selected only when ``PLANTPULSE_STORAGE_PROVIDER=firestore``.  Work-order
execution, the latest finalized utterance, retrieval audits, and browser
metrics are kept in Firestore so an instance restart cannot reset the safety
boundary or the demo allowance.

The Firestore client is imported lazily.  That keeps local SQLite development
and the existing test suite usable when the optional deployment dependency is
not installed yet.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from .work_orders import (
    ActionState,
    ConfirmationDecision,
    ConfirmationRejected,
    ExecutionResult,
    InvalidReadback,
    InvalidTransition,
    PendingAction,
    PendingActionNotFound,
    SessionMismatch,
    WorkOrderError,
    _now,
    _parse_timestamp,
    _timestamp,
    classify_confirmation,
)


def _load_firestore() -> tuple[Any, Any]:
    """Return the Firestore module and its transaction decorator lazily."""

    try:
        from google.cloud import firestore
    except ImportError as error:  # pragma: no cover - exercised in deployment
        raise RuntimeError(
            "Firestore storage requires google-cloud-firestore to be installed."
        ) from error
    return firestore, firestore.transactional


def firestore_client() -> Any:
    """Create a client from ADC without accepting credential file paths."""

    firestore, _ = _load_firestore()
    return firestore.Client(
        project=os.getenv("GOOGLE_CLOUD_PROJECT") or None,
        database=os.getenv("PLANTPULSE_FIRESTORE_DATABASE", "(default)"),
    )


def _doc_data(snapshot: Any) -> dict[str, Any] | None:
    if snapshot is None or not getattr(snapshot, "exists", False):
        return None
    return dict(snapshot.to_dict() or {})


def _stream_documents(query: Any, limit: int) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for snapshot in query.limit(limit).stream():
        item = _doc_data(snapshot)
        if item is not None:
            items.append(item)
    return items


class FirestoreEventStore:
    """Firestore equivalent of the SQLite audit/metric/utterance methods."""

    def __init__(self, client: Any | None = None) -> None:
        self.client = client or firestore_client()
        try:
            self._firestore, self._transactional = _load_firestore()
        except RuntimeError:
            if client is None:
                raise
            self._firestore, self._transactional = None, None

    def initialize(self) -> None:
        # Firestore creates collections/documents on first write.  No startup
        # migration is performed, so local SQLite records stay local.
        return None

    def record_retrieval(self, **values: Any) -> None:
        retrieval_id = str(values["retrieval_id"])
        data = {
            "retrieval_id": retrieval_id,
            "session_id": str(values["session_id"]),
            "query": str(values["query"]),
            "equipment_id": str(values["equipment_id"]),
            "production_line": str(values["production_line"]),
            "retrieval_provider": str(values["retrieval_provider"]),
            "retrieval_mode": str(values["retrieval_mode"]),
            "grounding_status": str(values["grounding_status"]),
            "document_ids": list(values["document_ids"]),
            "results": list(values["results"]),
            "started_at": str(values["started_at"]),
            "completed_at": str(values["completed_at"]),
            "duration_ms": float(values["duration_ms"]),
        }
        self.client.collection("plantpulse_retrieval_audits").document(retrieval_id).set(data)

    def retrievals_for_session(self, session_id: str, limit: int = 20) -> list[dict[str, Any]]:
        query = self.client.collection("plantpulse_retrieval_audits").where(
            "session_id", "==", session_id
        )
        items = _stream_documents(query, limit)
        items.sort(key=lambda item: str(item.get("completed_at", "")), reverse=True)
        for item in items:
            item["document_ids"] = list(item.get("document_ids", []))
            item["results"] = list(item.get("results", []))
        return items[:limit]

    def record_session_metrics(self, **values: Any) -> dict[str, Any]:
        metric_id = uuid4().hex
        data = {"metric_id": metric_id, **values}
        self.client.collection("plantpulse_session_metrics").document(metric_id).set(data)
        return data

    def metrics_for_session(self, session_id: str, limit: int = 20) -> list[dict[str, Any]]:
        query = self.client.collection("plantpulse_session_metrics").where(
            "session_id", "==", session_id
        )
        items = _stream_documents(query, limit)
        items.sort(key=lambda item: str(item.get("recorded_at", "")), reverse=True)
        return items[:limit]

    def record_user_utterance(
        self,
        *,
        session_id: str,
        text: str,
        captured_at: str,
        client_turn_id: str | None = None,
    ) -> dict[str, Any]:
        if not session_id.strip() or not text.strip():
            raise ValueError("session_id and text are required")
        utterance_id = uuid4().hex
        data = {
            "utterance_id": utterance_id,
            "session_id": session_id,
            "text": text.strip(),
            "captured_at": captured_at,
            "client_turn_id": client_turn_id,
        }
        utterances = self.client.collection("plantpulse_session_utterances")
        latest = self.client.collection("plantpulse_session_latest").document(session_id)
        transaction = self.client.transaction()

        @_transaction_wrapper(self._transactional)
        def write_latest(tx: Any) -> None:
            # The per-session pointer is what confirmation reads inside its
            # execution transaction. The individual document remains as audit.
            tx.set(utterances.document(utterance_id), data)
            tx.set(latest, data)

        write_latest(transaction)
        return data

    def latest_user_utterance(
        self,
        *,
        session_id: str,
        after_captured_at: str | None = None,
    ) -> dict[str, Any] | None:
        data = _doc_data(
            self.client.collection("plantpulse_session_latest").document(session_id).get()
        )
        if data is None:
            return None
        if after_captured_at is not None and str(data.get("captured_at", "")) <= after_captured_at:
            return None
        return data


def _transaction_wrapper(decorator: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Allow deterministic fake clients in unit tests without weakening real transactions."""

    def identity(function: Callable[..., Any]) -> Callable[..., Any]:
        return function

    if decorator is None:
        return identity

    def wrapped(function: Callable[..., Any]) -> Callable[..., Any]:
        decorated = decorator(function)

        def invoke(transaction: Any) -> Any:
            # The production client exposes Firestore transaction internals;
            # the tests use a small deterministic transaction double.
            if not hasattr(transaction, "_read_only"):
                return function(transaction)
            return decorated(transaction)

        return invoke

    return wrapped


class FirestoreWorkOrderService:
    """Same public work-order interface as ``WorkOrderService``, backed by Firestore."""

    PENDING_COLLECTION = "plantpulse_pending_work_orders"
    WORK_ORDER_COLLECTION = "plantpulse_work_orders"
    IDEMPOTENCY_COLLECTION = "plantpulse_work_order_idempotency"

    def __init__(self, client: Any | None = None, event_store: FirestoreEventStore | None = None) -> None:
        self.client = client or firestore_client()
        try:
            self._firestore, self._transactional = _load_firestore()
        except RuntimeError:
            if client is None:
                raise
            self._firestore, self._transactional = None, None
        self.event_store = event_store or FirestoreEventStore(self.client)
        # The existing tools/tests use ``service.database`` for finalized
        # utterances. Keep that compatibility while exposing event methods.
        self.database = self.event_store

    def initialize(self) -> None:
        """Compatibility no-op; Firestore creates collections on first write."""

        self.event_store.initialize()

    def _run_transaction(self, callback: Callable[[Any], Any]) -> Any:
        transaction = self.client.transaction()

        @_transaction_wrapper(self._transactional)
        def execute(tx: Any) -> Any:
            return callback(tx)

        return execute(transaction)

    @staticmethod
    def _require_text(value: str, name: str) -> None:
        if not value or not value.strip():
            raise ValueError(f"{name} is required")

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
        for value, name in (
            (session_id, "session_id"),
            (equipment_id, "equipment_id"),
            (production_line, "production_line"),
            (issue_description, "issue_description"),
            (recommended_inspection, "recommended_inspection"),
        ):
            self._require_text(value, name)
        if priority not in {"low", "medium", "high"}:
            raise ValueError("priority must be low, medium, or high")
        if expires_in_seconds <= 0:
            raise ValueError("expires_in_seconds must be positive")

        now = _now()
        action_id = uuid4().hex
        idem = idempotency_key or action_id
        idem_doc = hashlib.sha256(idem.encode("utf-8")).hexdigest()
        action = {
            "pending_action_id": action_id,
            "session_id": session_id,
            "equipment_id": equipment_id,
            "production_line": production_line,
            "issue_description": issue_description,
            "recommended_inspection": recommended_inspection,
            "priority": priority,
            "supporting_document_ids": list(dict.fromkeys(supporting_document_ids)),
            "state": ActionState.PROPOSED.value,
            "proposal_version": 1,
            "readback_text": None,
            "readback_started_at": None,
            "readback_completed_at": None,
            "readback_completion_token": None,
            "confirmation_text": None,
            "confirmation_timestamp": None,
            "expires_at": _timestamp(now + timedelta(seconds=expires_in_seconds)),
            "idempotency_key": idem,
            "executed_work_order_id": None,
            "created_at": _timestamp(now),
            "updated_at": _timestamp(now),
        }
        pending_ref = self.client.collection(self.PENDING_COLLECTION).document(action_id)
        idem_ref = self.client.collection(self.IDEMPOTENCY_COLLECTION).document(idem_doc)

        def create(tx: Any) -> str:
            existing = _doc_data(idem_ref.get(transaction=tx))
            if existing:
                return str(existing["pending_action_id"])
            tx.create(pending_ref, action)
            tx.create(idem_ref, {"pending_action_id": action_id, "created_at": _timestamp(now)})
            return action_id

        created_id = self._run_transaction(create)
        return self.get_pending(created_id, session_id=session_id)

    def begin_readback(self, pending_action_id: str, *, session_id: str) -> PendingAction:
        now = _timestamp(_now())
        token = uuid4().hex

        def update(tx: Any) -> None:
            ref, row = self._load_for_update(tx, pending_action_id, session_id)
            self._ensure_not_expired(tx, ref, row, now)
            self._require_state(row, ActionState.PROPOSED)
            tx.update(ref, {
                "state": ActionState.READBACK_IN_PROGRESS.value,
                "readback_started_at": now,
                "readback_completion_token": token,
                "updated_at": now,
            })

        self._run_transaction(update)
        return self.get_pending(pending_action_id, session_id=session_id)

    def complete_readback(self, pending_action_id: str, *, session_id: str, readback_text: str) -> PendingAction:
        return self._complete_readback(
            pending_action_id,
            session_id=session_id,
            readback_text=readback_text,
            playback_token=None,
        )

    def complete_readback_after_playback(
        self,
        pending_action_id: str,
        *,
        session_id: str,
        readback_text: str,
        playback_token: str,
    ) -> PendingAction:
        if not playback_token.strip():
            raise InvalidReadback("A playback completion token is required.")
        return self._complete_readback(
            pending_action_id,
            session_id=session_id,
            readback_text=readback_text,
            playback_token=playback_token,
        )

    def _complete_readback(
        self,
        pending_action_id: str,
        *,
        session_id: str,
        readback_text: str,
        playback_token: str | None,
    ) -> PendingAction:
        if not readback_text.strip():
            raise InvalidReadback("The complete spoken read-back is required.")
        now = _timestamp(_now())

        def update(tx: Any) -> None:
            ref, row = self._load_for_update(tx, pending_action_id, session_id)
            self._ensure_not_expired(tx, ref, row, now)
            self._require_state(row, ActionState.READBACK_IN_PROGRESS)
            if playback_token is not None and row.get("readback_completion_token") != playback_token:
                raise InvalidReadback("The playback completion token is invalid or stale.")
            self._validate_readback(row, readback_text)
            tx.update(ref, {
                "state": ActionState.AWAITING_CONFIRMATION.value,
                "readback_text": readback_text.strip(),
                "readback_completed_at": now,
                "readback_completion_token": None,
                "updated_at": now,
            })

        self._run_transaction(update)
        return self.get_pending(pending_action_id, session_id=session_id)

    def invalidate_readback(self, pending_action_id: str, *, session_id: str) -> PendingAction:
        now = _timestamp(_now())

        def update(tx: Any) -> None:
            ref, row = self._load_for_update(tx, pending_action_id, session_id)
            self._ensure_not_expired(tx, ref, row, now)
            if row["state"] not in {ActionState.READBACK_IN_PROGRESS.value, ActionState.AWAITING_CONFIRMATION.value}:
                raise InvalidTransition("Only an active read-back can be restarted.")
            tx.update(ref, {
                "state": ActionState.PROPOSED.value,
                "readback_text": None,
                "readback_started_at": None,
                "readback_completed_at": None,
                "readback_completion_token": None,
                "confirmation_text": None,
                "confirmation_timestamp": None,
                "proposal_version": int(row["proposal_version"]) + 1,
                "updated_at": now,
            })

        self._run_transaction(update)
        return self.get_pending(pending_action_id, session_id=session_id)

    def confirm_and_execute(self, pending_action_id: str, *, session_id: str, confirmation_text: str) -> ExecutionResult:
        now = _timestamp(_now())
        pending_ref = self.client.collection(self.PENDING_COLLECTION).document(pending_action_id)
        utterance_ref = self.client.collection("plantpulse_session_latest").document(session_id)
        counter_ref = self.client.collection("plantpulse_metadata").document("work_order_counter")
        result: dict[str, Any]

        def execute(tx: Any) -> dict[str, Any]:
            row = _doc_data(pending_ref.get(transaction=tx))
            if row is None:
                raise PendingActionNotFound(pending_action_id)
            if row["session_id"] != session_id:
                raise SessionMismatch("The pending action belongs to another session.")
            if row["state"] == ActionState.EXECUTED.value and row.get("executed_work_order_id"):
                work_ref = self.client.collection(self.WORK_ORDER_COLLECTION).document(
                    str(row["executed_work_order_id"])
                )
                work = _doc_data(work_ref.get(transaction=tx))
                if work is None:
                    raise WorkOrderError("The pending action references a missing work order.")
                return {"status": "ALREADY_EXECUTED", "work": work}
            self._ensure_not_expired(tx, pending_ref, row, now)
            self._require_state(row, ActionState.AWAITING_CONFIRMATION)
            if not row.get("readback_completed_at"):
                raise InvalidTransition("A complete read-back must precede confirmation.")

            utterance = _doc_data(utterance_ref.get(transaction=tx))
            if utterance is None or str(utterance.get("captured_at", "")) <= str(row["readback_completed_at"]):
                raise ConfirmationRejected(
                    ConfirmationDecision.AMBIGUOUS,
                    "A subsequent user confirmation utterance was not recorded; the work order remains pending.",
                )
            decision = classify_confirmation(str(utterance.get("text", "")))
            if decision is ConfirmationDecision.EXPLICIT_NO:
                tx.update(pending_ref, {"state": ActionState.CANCELLED.value, "updated_at": now})
                return {"status": "CANCELLED", "decision": decision.value}
            if decision is ConfirmationDecision.AMBIGUOUS:
                raise ConfirmationRejected(
                    decision,
                    "Confirmation was ambiguous; the work order remains pending.",
                )

            counter = _doc_data(counter_ref.get(transaction=tx)) or {"next_id": 1}
            work_order_id = int(counter.get("next_id", 1))
            work_order_number = f"WO-{work_order_id:04d}"
            work_ref = self.client.collection(self.WORK_ORDER_COLLECTION).document(str(work_order_id))
            work = {
                "id": work_order_id,
                "work_order_number": work_order_number,
                "session_id": session_id,
                "pending_action_id": pending_action_id,
                "equipment_id": row["equipment_id"],
                "production_line": row["production_line"],
                "issue_description": row["issue_description"],
                "recommended_inspection": row["recommended_inspection"],
                "priority": row["priority"],
                "status": "OPEN",
                "source_document_ids": list(row.get("supporting_document_ids", [])),
                "confirmation_text": str(utterance.get("text", "")).strip(),
                "confirmation_timestamp": now,
                "created_at": now,
                "idempotency_key": row["idempotency_key"],
            }
            # All writes are in one transaction. A retry sees the executed
            # pending action and returns its existing work order.
            tx.set(counter_ref, {"next_id": work_order_id + 1}, merge=True)
            tx.create(work_ref, work)
            tx.update(pending_ref, {
                "state": ActionState.EXECUTED.value,
                "confirmation_text": work["confirmation_text"],
                "confirmation_timestamp": now,
                "executed_work_order_id": work_order_id,
                "updated_at": now,
            })
            return {"status": "EXECUTED", "work": work}

        result = self._run_transaction(execute)
        if result.get("status") == "CANCELLED":
            raise ConfirmationRejected(ConfirmationDecision.EXPLICIT_NO, "The pending work order was cancelled.")
        work = result["work"]
        return ExecutionResult(
            result["status"],
            pending_action_id,
            int(work["id"]),
            str(work["work_order_number"]),
        )

    def cancel(self, pending_action_id: str, *, session_id: str) -> PendingAction:
        now = _timestamp(_now())

        def update(tx: Any) -> None:
            ref, row = self._load_for_update(tx, pending_action_id, session_id)
            if row["state"] == ActionState.EXECUTED.value:
                raise InvalidTransition("An executed work order cannot be cancelled here.")
            if row["state"] not in {ActionState.CANCELLED.value, ActionState.EXPIRED.value}:
                tx.update(ref, {"state": ActionState.CANCELLED.value, "updated_at": now})

        self._run_transaction(update)
        return self.get_pending(pending_action_id, session_id=session_id)

    def modify_proposal(self, pending_action_id: str, *, session_id: str, priority: str | None = None,
                        recommended_inspection: str | None = None, issue_description: str | None = None,
                        expires_in_seconds: int = 300) -> PendingAction:
        if priority is not None and priority not in {"low", "medium", "high"}:
            raise ValueError("priority must be low, medium, or high")
        if expires_in_seconds <= 0:
            raise ValueError("expires_in_seconds must be positive")
        now_dt = _now()
        now = _timestamp(now_dt)

        def update(tx: Any) -> None:
            ref, row = self._load_for_update(tx, pending_action_id, session_id)
            if row["state"] in {ActionState.EXECUTED.value, ActionState.CANCELLED.value, ActionState.EXPIRED.value}:
                raise InvalidTransition("This work-order proposal can no longer be modified.")
            tx.update(ref, {
                "priority": priority or row["priority"],
                "recommended_inspection": recommended_inspection or row["recommended_inspection"],
                "issue_description": issue_description or row["issue_description"],
                "state": ActionState.PROPOSED.value,
                "proposal_version": int(row["proposal_version"]) + 1,
                "readback_text": None,
                "readback_started_at": None,
                "readback_completed_at": None,
                "readback_completion_token": None,
                "confirmation_text": None,
                "confirmation_timestamp": None,
                "expires_at": _timestamp(now_dt + timedelta(seconds=expires_in_seconds)),
                "idempotency_key": uuid4().hex,
                "updated_at": now,
            })

        self._run_transaction(update)
        return self.get_pending(pending_action_id, session_id=session_id)

    def get_pending(self, pending_action_id: str, *, session_id: str | None = None) -> PendingAction:
        ref = self.client.collection(self.PENDING_COLLECTION).document(pending_action_id)
        row = _doc_data(ref.get())
        if row is None:
            raise PendingActionNotFound(pending_action_id)
        if session_id is not None and row["session_id"] != session_id:
            raise SessionMismatch("The pending action belongs to another session.")
        if row["state"] not in {ActionState.EXECUTED.value, ActionState.CANCELLED.value, ActionState.EXPIRED.value, ActionState.FAILED.value} and _parse_timestamp(row["expires_at"]) <= _now():
            def expire(tx: Any) -> None:
                current = _doc_data(ref.get(transaction=tx))
                if current and current["state"] not in {ActionState.EXECUTED.value, ActionState.CANCELLED.value, ActionState.EXPIRED.value, ActionState.FAILED.value}:
                    tx.update(ref, {"state": ActionState.EXPIRED.value, "updated_at": _timestamp(_now())})
            self._run_transaction(expire)
            row = _doc_data(ref.get()) or row
        return self._to_pending(row)

    def count_work_orders(self) -> int:
        return sum(1 for _ in self.client.collection(self.WORK_ORDER_COLLECTION).stream())

    def list_work_orders(self, limit: int = 20) -> list[dict[str, Any]]:
        items = _stream_documents(self.client.collection(self.WORK_ORDER_COLLECTION), limit)
        items.sort(key=lambda item: int(item.get("id", 0)), reverse=True)
        return [self._work_order_dict(item) for item in items[:limit]]

    def list_work_orders_for_session(self, session_id: str, limit: int = 20) -> list[dict[str, Any]]:
        query = self.client.collection(self.WORK_ORDER_COLLECTION).where("session_id", "==", session_id)
        items = _stream_documents(query, limit)
        items.sort(key=lambda item: int(item.get("id", 0)), reverse=True)
        return [self._work_order_dict(item) for item in items[:limit]]

    def list_pending_actions(self, session_id: str, limit: int = 20) -> list[dict[str, Any]]:
        query = self.client.collection(self.PENDING_COLLECTION).where("session_id", "==", session_id)
        items = _stream_documents(query, limit)
        items.sort(key=lambda item: str(item.get("created_at", "")), reverse=True)
        for item in items:
            item["supporting_document_ids"] = list(item.get("supporting_document_ids", []))
            item.pop("readback_completion_token", None)
        return items[:limit]

    def get_work_order(self, work_order_id: int) -> dict[str, Any] | None:
        item = _doc_data(self.client.collection(self.WORK_ORDER_COLLECTION).document(str(work_order_id)).get())
        return self._work_order_dict(item) if item else None

    def _load_for_update(self, tx: Any, pending_action_id: str, session_id: str) -> tuple[Any, dict[str, Any]]:
        ref = self.client.collection(self.PENDING_COLLECTION).document(pending_action_id)
        # In google-cloud-firestore 2.34+, Transaction.get(document_ref)
        # returns a generator. DocumentReference.get(transaction=tx) keeps a
        # single-document read as a DocumentSnapshot across supported client
        # versions and preserves the transaction boundary.
        row = _doc_data(ref.get(transaction=tx))
        if row is None:
            raise PendingActionNotFound(pending_action_id)
        if row["session_id"] != session_id:
            raise SessionMismatch("The pending action belongs to another session.")
        return ref, row

    @staticmethod
    def _ensure_not_expired(tx: Any, ref: Any, row: dict[str, Any], now: str) -> None:
        if row["state"] in {ActionState.EXECUTED.value, ActionState.CANCELLED.value, ActionState.EXPIRED.value, ActionState.FAILED.value}:
            return
        if _parse_timestamp(row["expires_at"]) <= _parse_timestamp(now):
            tx.update(ref, {"state": ActionState.EXPIRED.value, "updated_at": now})
            raise InvalidTransition("The pending work-order proposal has expired.")

    @staticmethod
    def _require_state(row: dict[str, Any], expected: ActionState) -> None:
        if row["state"] != expected.value:
            raise InvalidTransition(f"Expected {expected.value}, found {row['state']}.")

    @staticmethod
    def _validate_readback(row: dict[str, Any], readback_text: str) -> None:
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

    @staticmethod
    def _to_pending(row: dict[str, Any]) -> PendingAction:
        return PendingAction(
            pending_action_id=str(row["pending_action_id"]),
            session_id=str(row["session_id"]),
            equipment_id=str(row["equipment_id"]),
            production_line=str(row["production_line"]),
            issue_description=str(row["issue_description"]),
            recommended_inspection=str(row["recommended_inspection"]),
            priority=str(row["priority"]),
            supporting_document_ids=tuple(row.get("supporting_document_ids", [])),
            state=ActionState(row["state"]),
            proposal_version=int(row["proposal_version"]),
            readback_text=row.get("readback_text"),
            readback_started_at=row.get("readback_started_at"),
            readback_completed_at=row.get("readback_completed_at"),
            readback_completion_token=row.get("readback_completion_token"),
            confirmation_text=row.get("confirmation_text"),
            confirmation_timestamp=row.get("confirmation_timestamp"),
            expires_at=str(row["expires_at"]),
            idempotency_key=str(row["idempotency_key"]),
            executed_work_order_id=(int(row["executed_work_order_id"]) if row.get("executed_work_order_id") is not None else None),
        )

    @staticmethod
    def _work_order_dict(item: dict[str, Any]) -> dict[str, Any]:
        result = dict(item)
        result["source_document_ids"] = json.dumps(item.get("source_document_ids", []), ensure_ascii=False)
        return result


def create_event_store() -> Any:
    """Select the audit/metrics backend without changing the local default."""

    if os.getenv("PLANTPULSE_STORAGE_PROVIDER", "sqlite").lower() == "firestore":
        return FirestoreEventStore()
    from .database import Database

    return Database()


def create_work_order_service() -> Any:
    """Select SQLite locally and Firestore for the explicitly configured deployment."""

    if os.getenv("PLANTPULSE_STORAGE_PROVIDER", "sqlite").lower() == "firestore":
        return FirestoreWorkOrderService()
    from .work_orders import WorkOrderService

    return WorkOrderService()
