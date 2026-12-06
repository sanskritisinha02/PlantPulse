import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from plantpulse_agent.services.database import Database
from plantpulse_agent.services.work_orders import (
    ActionState,
    ConfirmationDecision,
    ConfirmationRejected,
    InvalidReadback,
    InvalidTransition,
    SessionMismatch,
    WorkOrderService,
    classify_confirmation,
)


class WorkOrderStateMachineTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.service = WorkOrderService(Database(Path(self.temp_dir.name) / "plantpulse.db"))
        self.session_id = "session-1"

    def tearDown(self):
        self.temp_dir.cleanup()

    def make_proposal(self, **overrides):
        values = {
            "session_id": self.session_id,
            "equipment_id": "COMP-L3-01",
            "production_line": "LINE-3",
            "issue_description": "Compressor pressure drop reported",
            "recommended_inspection": "Qualified maintenance inspection",
            "priority": "high",
            "supporting_document_ids": ["SOP-COMP-001", "HIST-2026-014"],
        }
        values.update(overrides)
        return self.service.prepare_proposal(**values)

    def record_utterance(self, text):
        self.service.database.record_user_utterance(
            session_id=self.session_id,
            text=text,
            captured_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"),
        )

    def test_no_database_record_exists_before_confirmation(self):
        action = self.make_proposal()
        self.assertEqual(action.state, ActionState.PROPOSED)
        self.assertEqual(self.service.count_work_orders(), 0)

    def test_readback_must_complete_before_confirmation(self):
        action = self.make_proposal()
        with self.assertRaises(InvalidTransition):
            self.service.confirm_and_execute(action.pending_action_id, session_id=self.session_id, confirmation_text="Haan, confirm karo")
        self.service.begin_readback(action.pending_action_id, session_id=self.session_id)
        self.service.complete_readback(
            action.pending_action_id,
            session_id=self.session_id,
            readback_text="COMP-L3-01 LINE-3 compressor pressure drop ke liye high priority maintenance inspection work order.",
        )
        self.assertEqual(self.service.get_pending(action.pending_action_id).state, ActionState.AWAITING_CONFIRMATION)
        self.assertEqual(self.service.count_work_orders(), 0)

    def test_stale_playback_token_cannot_complete_readback(self):
        action = self.make_proposal()
        started = self.service.begin_readback(action.pending_action_id, session_id=self.session_id)
        with self.assertRaises(InvalidReadback):
            self.service.complete_readback_after_playback(
                action.pending_action_id,
                session_id=self.session_id,
                readback_text="COMP-L3-01 LINE-3 compressor pressure drop ke liye high priority maintenance inspection work order.",
                playback_token="stale-token",
            )
        current = self.service.get_pending(action.pending_action_id, session_id=self.session_id)
        self.assertEqual(current.state, ActionState.READBACK_IN_PROGRESS)
        self.assertEqual(current.readback_completion_token, started.readback_completion_token)
        self.assertEqual(self.service.count_work_orders(), 0)

    def test_interrupted_awaiting_confirmation_requires_new_readback(self):
        action = self.ready_for_confirmation()
        reset = self.service.invalidate_readback(action.pending_action_id, session_id=self.session_id)
        self.assertEqual(reset.state, ActionState.PROPOSED)
        with self.assertRaises(InvalidTransition):
            self.service.confirm_and_execute(
                action.pending_action_id,
                session_id=self.session_id,
                confirmation_text="Confirm",
            )
        self.assertEqual(self.service.count_work_orders(), 0)

    def test_ambiguous_confirmation_does_not_execute(self):
        action = self.ready_for_confirmation()
        self.record_utterance("Hmm")
        with self.assertRaises(ConfirmationRejected) as error:
            self.service.confirm_and_execute(action.pending_action_id, session_id=self.session_id, confirmation_text="Hmm")
        self.assertEqual(error.exception.decision, ConfirmationDecision.AMBIGUOUS)
        self.assertEqual(self.service.count_work_orders(), 0)
        self.assertEqual(self.service.get_pending(action.pending_action_id).state, ActionState.AWAITING_CONFIRMATION)

    def test_negative_confirmation_cancels_without_creating(self):
        action = self.ready_for_confirmation()
        self.record_utterance("Nahi, mat banao")
        with self.assertRaises(ConfirmationRejected) as error:
            self.service.confirm_and_execute(action.pending_action_id, session_id=self.session_id, confirmation_text="Nahi, mat banao")
        self.assertEqual(error.exception.decision, ConfirmationDecision.EXPLICIT_NO)
        self.assertEqual(self.service.count_work_orders(), 0)
        self.assertEqual(self.service.get_pending(action.pending_action_id).state, ActionState.CANCELLED)

    def test_explicit_confirmation_creates_exactly_one_and_is_idempotent(self):
        action = self.ready_for_confirmation()
        self.record_utterance("Haan, confirm karo")
        first = self.service.confirm_and_execute(action.pending_action_id, session_id=self.session_id, confirmation_text="Haan, confirm karo")
        second = self.service.confirm_and_execute(action.pending_action_id, session_id=self.session_id, confirmation_text="Haan, confirm karo")
        self.assertEqual(first.status, "EXECUTED")
        self.assertEqual(second.status, "ALREADY_EXECUTED")
        self.assertEqual(first.work_order_id, second.work_order_id)
        self.assertTrue(first.work_order_number.startswith("WO-"))
        self.assertEqual(self.service.count_work_orders(), 1)

    def test_modified_proposal_invalidates_previous_readback(self):
        action = self.ready_for_confirmation()
        modified = self.service.modify_proposal(action.pending_action_id, session_id=self.session_id, priority="medium")
        self.assertEqual(modified.state, ActionState.PROPOSED)
        self.assertEqual(modified.priority, "medium")
        self.assertGreater(modified.proposal_version, action.proposal_version)
        with self.assertRaises(InvalidTransition):
            self.service.confirm_and_execute(modified.pending_action_id, session_id=self.session_id, confirmation_text="Haan, confirm karo")

    def test_session_binding_is_enforced(self):
        action = self.make_proposal()
        with self.assertRaises(SessionMismatch):
            self.service.begin_readback(action.pending_action_id, session_id="another-session")
        self.assertEqual(self.service.count_work_orders(), 0)

    def test_persistence_survives_new_service_instance(self):
        action = self.ready_for_confirmation()
        self.record_utterance("yes")
        result = self.service.confirm_and_execute(action.pending_action_id, session_id=self.session_id, confirmation_text="yes")
        reopened = WorkOrderService(self.service.database.path)
        persisted = reopened.get_work_order(result.work_order_id)
        self.assertIsNotNone(persisted)
        self.assertEqual(persisted["work_order_number"], result.work_order_number)
        self.assertEqual(reopened.count_work_orders(), 1)

    def test_work_orders_can_be_filtered_by_executing_session(self):
        action = self.ready_for_confirmation()
        self.record_utterance("Confirm")
        result = self.service.confirm_and_execute(
            action.pending_action_id,
            session_id=self.session_id,
            confirmation_text="Confirm",
        )
        self.assertEqual(
            [item["work_order_number"] for item in self.service.list_work_orders_for_session(self.session_id)],
            [result.work_order_number],
        )
        self.assertEqual(self.service.list_work_orders_for_session("other-session"), [])

    def test_model_confirmation_without_subsequent_user_utterance_is_rejected(self):
        action = self.ready_for_confirmation()
        with self.assertRaises(ConfirmationRejected) as error:
            self.service.confirm_and_execute(
                action.pending_action_id,
                session_id=self.session_id,
                confirmation_text="Confirm",
            )
        self.assertEqual(error.exception.decision, ConfirmationDecision.AMBIGUOUS)
        self.assertEqual(self.service.get_pending(action.pending_action_id).state, ActionState.AWAITING_CONFIRMATION)
        self.assertEqual(self.service.count_work_orders(), 0)

    def ready_for_confirmation(self):
        action = self.make_proposal()
        self.service.begin_readback(action.pending_action_id, session_id=self.session_id)
        return self.service.complete_readback(
            action.pending_action_id,
            session_id=self.session_id,
            readback_text="COMP-L3-01 LINE-3 compressor pressure drop ke liye high priority maintenance inspection work order.",
        )


class ConfirmationClassifierTests(unittest.TestCase):
    def test_examples_are_classified_conservatively(self):
        self.assertEqual(classify_confirmation("Haan, confirm karo"), ConfirmationDecision.EXPLICIT_YES)
        self.assertEqual(classify_confirmation("Nahi, mat banao"), ConfirmationDecision.EXPLICIT_NO)
        self.assertEqual(classify_confirmation("Hmm"), ConfirmationDecision.AMBIGUOUS)

    def test_unrelated_background_speech_cannot_be_confirmation(self):
        self.assertEqual(
            classify_confirmation("Please confirm the water cleaning"),
            ConfirmationDecision.AMBIGUOUS,
        )


if __name__ == "__main__":
    unittest.main()
