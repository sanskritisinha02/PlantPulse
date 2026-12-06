"""Small server-side guard for the public hackathon demo.

The browser never receives the configured access code.  In Cloud Run mode the
token, active-session counter, and retrieval allowance are kept in Firestore,
so a refresh or instance restart cannot reset the allowance.  Local SQLite
development keeps an in-memory implementation unless demo protection is
explicitly enabled with a Firestore storage provider.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import threading
from datetime import datetime, timedelta, timezone
from typing import Any


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _stamp(value: datetime) -> str:
    return value.isoformat(timespec="microseconds")


def _expired(value: str | None) -> bool:
    if not value:
        return True
    try:
        return datetime.fromisoformat(value) <= _now()
    except ValueError:
        return True


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class DemoProtection:
    """Access, ownership, concurrency and aggregate usage checks."""

    def __init__(self, client: Any | None = None) -> None:
        self.required = os.getenv("PLANTPULSE_REQUIRE_DEMO_ACCESS", "FALSE").upper() == "TRUE"
        self.access_code = os.getenv("PLANTPULSE_DEMO_ACCESS_CODE", "")
        self.reviewer_access_expires_at = os.getenv("PLANTPULSE_REVIEWER_ACCESS_EXPIRES_AT", "")
        if self.required and not self.access_code:
            raise RuntimeError(
                "PLANTPULSE_REQUIRE_DEMO_ACCESS is enabled but PLANTPULSE_DEMO_ACCESS_CODE is unset."
            )
        self.max_concurrent_sessions = max(
            1, int(os.getenv("PLANTPULSE_MAX_CONCURRENT_SESSIONS", "1"))
        )
        self.max_session_seconds = min(
            180, max(30, int(os.getenv("PLANTPULSE_MAX_SESSION_SECONDS", "180")))
        )
        self.max_retrievals_per_session = max(
            1, int(os.getenv("PLANTPULSE_MAX_ENTERPRISE_RETRIEVALS_PER_SESSION", "5"))
        )
        self.max_total_retrievals = max(
            1, int(os.getenv("PLANTPULSE_MAX_TOTAL_ENTERPRISE_RETRIEVALS", "20"))
        )
        self._lock = threading.RLock()
        self._tokens: dict[str, dict[str, Any]] = {}
        self._sessions: dict[str, dict[str, Any]] = {}
        self._retrieval_counts: dict[str, int] = {}
        self._total_retrievals = 0
        self._active_sessions: dict[str, str] = {}
        self._client = client
        self._transactional = None
        if self._uses_firestore:
            from .firestore import _load_firestore, firestore_client

            self._client = client or firestore_client()
            _, self._transactional = _load_firestore()

    @property
    def _uses_firestore(self) -> bool:
        return os.getenv("PLANTPULSE_STORAGE_PROVIDER", "sqlite").lower() == "firestore"

    @property
    def configured(self) -> bool:
        return bool(self.required and self.access_code)

    def issue_access(self, candidate: str) -> str | None:
        if not self.required:
            return "local-development-access"
        if not self.access_code or not hmac.compare_digest(candidate, self.access_code):
            return None
        return self._issue_session_token()

    def issue_reviewer_access(self, candidate: str) -> str | None:
        """Exchange an expiring HMAC reviewer link for a normal demo session.

        The signing key remains the server-only demo access code. The URL
        contains only an expiry and a one-way signature, never the access code
        itself or a reusable Firestore session cookie.
        """

        if not self.required or not self.access_code:
            return None
        try:
            expiry_epoch = int(datetime.fromisoformat(self.reviewer_access_expires_at).timestamp())
            candidate_expiry, signature = candidate.split(".", 1)
            if int(candidate_expiry) != expiry_epoch or expiry_epoch <= int(_now().timestamp()):
                return None
        except (AttributeError, TypeError, ValueError):
            return None
        expected = hmac.new(
            self.access_code.encode("utf-8"),
            f"plantpulse-reviewer:{expiry_epoch}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return None
        return self._issue_session_token()

    def _issue_session_token(self) -> str:
        token = secrets.token_urlsafe(32)
        record = {
            "token_hash": _token_hash(token),
            "issued_at": _stamp(_now()),
            "expires_at": _stamp(_now() + timedelta(hours=12)),
        }
        if self._uses_firestore:
            self._client.collection("plantpulse_demo_access").document(record["token_hash"]).set(record)
        else:
            with self._lock:
                self._tokens[record["token_hash"]] = record
        return token

    def validate_token(self, token: str | None) -> bool:
        if not self.required:
            return True
        if not token:
            return False
        key = _token_hash(token)
        if self._uses_firestore:
            snapshot = self._client.collection("plantpulse_demo_access").document(key).get()
            data = snapshot.to_dict() if getattr(snapshot, "exists", False) else None
        else:
            with self._lock:
                data = self._tokens.get(key)
        return bool(data and not _expired(data.get("expires_at")))

    def bind_session(self, token: str | None, session_id: str, user_id: str) -> bool:
        if not self.validate_token(token):
            return False
        owner = {"token_hash": _token_hash(token or "local"), "user_id": user_id, "session_id": session_id}
        if self._uses_firestore:
            ref = self._client.collection("plantpulse_demo_sessions").document(session_id)
            existing = ref.get()
            existing_data = existing.to_dict() if getattr(existing, "exists", False) else None
            if existing_data and existing_data.get("token_hash") != owner["token_hash"]:
                return False
            ref.set(owner, merge=True)
        else:
            with self._lock:
                existing = self._sessions.get(session_id)
                if existing and existing.get("token_hash") != owner["token_hash"]:
                    return False
                self._sessions[session_id] = owner
        return True

    def authorize_session(self, token: str | None, session_id: str) -> bool:
        if not self.validate_token(token):
            return False
        if not self.required:
            return True
        key = _token_hash(token or "")
        if self._uses_firestore:
            data = self._client.collection("plantpulse_demo_sessions").document(session_id).get().to_dict()
        else:
            with self._lock:
                data = self._sessions.get(session_id)
        return bool(data and data.get("token_hash") == key)

    def register_live_session(self, token: str | None, session_id: str) -> bool:
        if not self.authorize_session(token, session_id):
            return False
        expires_at = _stamp(_now() + timedelta(seconds=self.max_session_seconds))
        if self._uses_firestore:
            counter_ref = self._client.collection("plantpulse_demo_counters").document("active_sessions")
            session_ref = self._client.collection("plantpulse_demo_active").document(session_id)

            def register(tx: Any) -> bool:
                counter = counter_ref.get(transaction=tx).to_dict() or {}
                active = int(counter.get("count", 0))
                current = session_ref.get(transaction=tx).to_dict()
                if current and not _expired(current.get("expires_at")):
                    return True
                if str(counter.get("expires_at", "")) and _expired(counter.get("expires_at")):
                    active = 0
                if active >= self.max_concurrent_sessions:
                    return False
                tx.set(counter_ref, {"count": active + 1, "expires_at": expires_at}, merge=True)
                tx.set(session_ref, {"session_id": session_id, "expires_at": expires_at}, merge=True)
                return True

            transaction = self._client.transaction()
            from .firestore import _transaction_wrapper

            @_transaction_wrapper(self._transactional)
            def execute(tx: Any) -> bool:
                return register(tx)

            return bool(execute(transaction))

        with self._lock:
            self._active_sessions = {
                key: value for key, value in self._active_sessions.items() if not _expired(value)
            }
            if session_id in self._active_sessions:
                return True
            if len(self._active_sessions) >= self.max_concurrent_sessions:
                return False
            self._active_sessions[session_id] = expires_at
            return True

    def release_live_session(self, session_id: str) -> None:
        if self._uses_firestore:
            counter_ref = self._client.collection("plantpulse_demo_counters").document("active_sessions")
            session_ref = self._client.collection("plantpulse_demo_active").document(session_id)
            transaction = self._client.transaction()

            def release(tx: Any) -> None:
                current = session_ref.get(transaction=tx).to_dict()
                counter = counter_ref.get(transaction=tx).to_dict() or {}
                if current:
                    tx.delete(session_ref)
                    tx.set(counter_ref, {"count": max(0, int(counter.get("count", 0)) - 1)}, merge=True)

            from .firestore import _transaction_wrapper

            @_transaction_wrapper(self._transactional)
            def execute(tx: Any) -> None:
                release(tx)

            execute(transaction)
            return
        with self._lock:
            self._active_sessions.pop(session_id, None)

    def consume_enterprise_retrieval(self, session_id: str) -> bool:
        """Atomically enforce both per-session and aggregate request budgets."""

        if not session_id:
            return False
        if self._uses_firestore:
            total_ref = self._client.collection("plantpulse_demo_counters").document("enterprise_retrievals")
            session_ref = self._client.collection("plantpulse_demo_retrievals").document(session_id)
            transaction = self._client.transaction()

            def consume(tx: Any) -> bool:
                total = total_ref.get(transaction=tx).to_dict() or {}
                current = session_ref.get(transaction=tx).to_dict() or {}
                total_count = int(total.get("count", 0))
                session_count = int(current.get("count", 0))
                if total_count >= self.max_total_retrievals or session_count >= self.max_retrievals_per_session:
                    return False
                tx.set(total_ref, {"count": total_count + 1}, merge=True)
                tx.set(session_ref, {"count": session_count + 1, "updated_at": _stamp(_now())}, merge=True)
                return True

            from .firestore import _transaction_wrapper

            @_transaction_wrapper(self._transactional)
            def execute(tx: Any) -> bool:
                return consume(tx)

            return bool(execute(transaction))

        with self._lock:
            current = self._retrieval_counts.get(session_id, 0)
            if self._total_retrievals >= self.max_total_retrievals or current >= self.max_retrievals_per_session:
                return False
            self._retrieval_counts[session_id] = current + 1
            self._total_retrievals += 1
            return True


_INSTANCE: DemoProtection | None = None


def get_demo_protection() -> DemoProtection:
    global _INSTANCE
    if _INSTANCE is None:
        _INSTANCE = DemoProtection()
    return _INSTANCE
