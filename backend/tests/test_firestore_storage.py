import os
import unittest
import hashlib
import hmac
from datetime import datetime, timezone
from unittest.mock import patch

from plantpulse_agent.services.demo_protection import DemoProtection
from plantpulse_agent.services.firestore import FirestoreWorkOrderService
from plantpulse_agent.services.work_orders import (
    ActionState,
    ConfirmationDecision,
    ConfirmationRejected,
    SessionMismatch,
)


class FakeSnapshot:
    def __init__(self, data):
        self._data = dict(data) if data is not None else None
        self.exists = data is not None

    def to_dict(self):
        return dict(self._data or {})


class FakeDocument:
    def __init__(self, client, collection, document_id):
        self.client = client
        self.collection_name = collection
        self.document_id = document_id

    @property
    def key(self):
        return (self.collection_name, self.document_id)

    def get(self, transaction=None):
        return FakeSnapshot(self.client.documents.get(self.key))

    def set(self, data, merge=False):
        if merge:
            current = self.client.documents.setdefault(self.key, {})
            current.update(data)
        else:
            self.client.documents[self.key] = dict(data)

    def create(self, data):
        if self.key in self.client.documents:
            raise RuntimeError("already exists")
        self.client.documents[self.key] = dict(data)


class FakeQuery:
    def __init__(self, client, collection, field=None, value=None):
        self.client = client
        self.collection_name = collection
        self.field = field
        self.value = value
        self.max_items = None

    def where(self, field, operator, value):
        assert operator == "=="
        return FakeQuery(self.client, self.collection_name, field, value)

    def limit(self, value):
        self.max_items = value
        return self

    def stream(self):
        rows = []
        for (collection, _), data in self.client.documents.items():
            if collection != self.collection_name:
                continue
            if self.field is not None and data.get(self.field) != self.value:
                continue
            rows.append(FakeSnapshot(data))
        return rows[: self.max_items] if self.max_items is not None else rows


class FakeCollection(FakeQuery):
    def document(self, document_id):
        return FakeDocument(self.client, self.collection_name, document_id)


class FakeTransaction:
    def __init__(self, client):
        self.client = client

    def get(self, ref):
        # google-cloud-firestore 2.34 returns a generator from
        # Transaction.get(DocumentReference). The production adapter must not
        # mistake that generator for a missing DocumentSnapshot.
        yield ref.get(transaction=self)

    def create(self, ref, data):
        ref.create(data)

    def set(self, ref, data, merge=False):
        ref.set(data, merge=merge)

    def update(self, ref, data):
        current = self.client.documents.get(ref.key)
        if current is None:
            raise RuntimeError("missing document")
        current.update(data)

    def delete(self, ref):
        self.client.documents.pop(ref.key, None)


class FakeClient:
    def __init__(self):
        self.documents = {}

    def collection(self, collection):
        return FakeCollection(self, collection)

    def transaction(self):
        return FakeTransaction(self)


class FirestoreWorkOrderTests(unittest.TestCase):
    def setUp(self):
        self.client = FakeClient()
        self.service = FirestoreWorkOrderService(self.client)
        self.session_id = "firestore-session"

    def ready(self):
        action = self.service.prepare_proposal(
            session_id=self.session_id,
            equipment_id="COMP-L3-01",
            production_line="LINE-3",
            issue_description="Compressor pressure drop reported",
            recommended_inspection="Qualified maintenance inspection",
            priority="high",
            supporting_document_ids=["SOP-COMP-001", "HIST-2026-014"],
            idempotency_key="same-proposal",
        )
        self.service.begin_readback(action.pending_action_id, session_id=self.session_id)
        return self.service.complete_readback(
            action.pending_action_id,
            session_id=self.session_id,
            readback_text="COMP-L3-01 LINE-3 compressor pressure drop high priority maintenance inspection work order",
        )

    def record(self, text):
        self.service.database.record_user_utterance(
            session_id=self.session_id,
            text=text,
            captured_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"),
        )

    def test_pending_state_survives_new_service_and_session_binding(self):
        action = self.service.prepare_proposal(
            session_id=self.session_id,
            equipment_id="COMP-L3-01",
            production_line="LINE-3",
            issue_description="Compressor pressure drop",
            recommended_inspection="Qualified maintenance inspection",
            priority="medium",
        )
        reopened = FirestoreWorkOrderService(self.client)
        self.assertEqual(reopened.get_pending(action.pending_action_id).state, ActionState.PROPOSED)
        with self.assertRaises(SessionMismatch):
            reopened.begin_readback(action.pending_action_id, session_id="other-session")

    def test_ambiguous_confirmation_does_not_execute(self):
        action = self.ready()
        self.record("Okay")
        with self.assertRaises(ConfirmationRejected) as error:
            self.service.confirm_and_execute(
                action.pending_action_id,
                session_id=self.session_id,
                confirmation_text="Okay",
            )
        self.assertEqual(error.exception.decision, ConfirmationDecision.AMBIGUOUS)
        self.assertEqual(self.service.count_work_orders(), 0)

    def test_confirm_is_transactionally_idempotent_and_preserves_provenance(self):
        action = self.ready()
        self.record("Confirm")
        first = self.service.confirm_and_execute(
            action.pending_action_id,
            session_id=self.session_id,
            confirmation_text="Confirm",
        )
        second = self.service.confirm_and_execute(
            action.pending_action_id,
            session_id=self.session_id,
            confirmation_text="Confirm",
        )
        self.assertEqual(first.status, "EXECUTED")
        self.assertEqual(second.status, "ALREADY_EXECUTED")
        self.assertEqual(first.work_order_id, second.work_order_id)
        self.assertEqual(self.service.count_work_orders(), 1)
        work_order = self.service.get_work_order(first.work_order_id)
        self.assertEqual(work_order["source_document_ids"], '["SOP-COMP-001", "HIST-2026-014"]')


class DemoProtectionTests(unittest.TestCase):
    def test_reviewer_link_exchanges_for_bounded_demo_session(self):
        expiry = "2099-01-01T00:00:00+00:00"
        expiry_epoch = int(datetime.fromisoformat(expiry).timestamp())
        signature = hmac.new(
            b"owner-only-code",
            f"plantpulse-reviewer:{expiry_epoch}".encode(),
            hashlib.sha256,
        ).hexdigest()
        reviewer_link_token = f"{expiry_epoch}.{signature}"
        with patch.dict(
            os.environ,
            {
                "PLANTPULSE_REQUIRE_DEMO_ACCESS": "TRUE",
                "PLANTPULSE_DEMO_ACCESS_CODE": "owner-only-code",
                "PLANTPULSE_REVIEWER_ACCESS_EXPIRES_AT": expiry,
                "PLANTPULSE_STORAGE_PROVIDER": "sqlite",
            },
            clear=False,
        ):
            protection = DemoProtection()
            self.assertIsNone(protection.issue_reviewer_access("wrong-token"))
            session_token = protection.issue_reviewer_access(reviewer_link_token)
            self.assertTrue(session_token)
            self.assertTrue(protection.validate_token(session_token))
            self.assertNotEqual(session_token, reviewer_link_token)

    def test_expired_reviewer_link_is_rejected(self):
        expiry = "2000-01-01T00:00:00+00:00"
        expiry_epoch = int(datetime.fromisoformat(expiry).timestamp())
        signature = hmac.new(
            b"owner-only-code",
            f"plantpulse-reviewer:{expiry_epoch}".encode(),
            hashlib.sha256,
        ).hexdigest()
        with patch.dict(
            os.environ,
            {
                "PLANTPULSE_REQUIRE_DEMO_ACCESS": "TRUE",
                "PLANTPULSE_DEMO_ACCESS_CODE": "owner-only-code",
                "PLANTPULSE_REVIEWER_ACCESS_EXPIRES_AT": expiry,
                "PLANTPULSE_STORAGE_PROVIDER": "sqlite",
            },
            clear=False,
        ):
            self.assertIsNone(
                DemoProtection().issue_reviewer_access(f"{expiry_epoch}.{signature}")
            )

    def test_access_ownership_concurrency_and_shared_budget_guards(self):
        with patch.dict(
            os.environ,
            {
                "PLANTPULSE_REQUIRE_DEMO_ACCESS": "TRUE",
                "PLANTPULSE_DEMO_ACCESS_CODE": "owner-only-code",
                "PLANTPULSE_STORAGE_PROVIDER": "sqlite",
                "PLANTPULSE_MAX_CONCURRENT_SESSIONS": "1",
                "PLANTPULSE_MAX_ENTERPRISE_RETRIEVALS_PER_SESSION": "2",
                "PLANTPULSE_MAX_TOTAL_ENTERPRISE_RETRIEVALS": "2",
            },
            clear=False,
        ):
            protection = DemoProtection()
            self.assertIsNone(protection.issue_access("wrong"))
            token = protection.issue_access("owner-only-code")
            self.assertTrue(protection.bind_session(token, "session-a", "user-a"))
            self.assertFalse(protection.authorize_session(token, "session-b"))
            self.assertTrue(protection.register_live_session(token, "session-a"))
            self.assertFalse(protection.register_live_session(token, "session-b"))
            self.assertTrue(protection.consume_enterprise_retrieval("session-a"))
            self.assertTrue(protection.consume_enterprise_retrieval("session-a"))
            self.assertFalse(protection.consume_enterprise_retrieval("session-a"))
            protection.release_live_session("session-a")


if __name__ == "__main__":
    unittest.main()
