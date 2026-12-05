import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from plantpulse_agent.agent import root_agent
from plantpulse_agent.services.database import Database
from plantpulse_agent.services.work_orders import WorkOrderService
from plantpulse_agent.tools import agent_tools


class AgentToolIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        agent_tools._work_order_service = WorkOrderService(
            Database(Path(self.temp_dir.name) / "plantpulse.db")
        )
        agent_tools._retrieval_database = Database(
            Path(self.temp_dir.name) / "retrieval-audit.db"
        )
        agent_tools._retrieval_database.initialize()
        self.context = SimpleNamespace(
            session=SimpleNamespace(id="adk-session-1"),
            state={},
        )

    def tearDown(self):
        agent_tools._work_order_service = None
        agent_tools._retrieval_database = Database()
        self.temp_dir.cleanup()

    def record_utterance(self, text):
        agent_tools.get_work_order_service().database.record_user_utterance(
            session_id=self.context.session.id,
            text=text,
            captured_at="2026-12-06T10:00:01.123456+00:00",
        )

    def test_agent_exposes_prototype_tools(self):
        names = {
            getattr(tool, "name", getattr(tool, "__name__", ""))
            for tool in root_agent.tools
        }
        self.assertTrue(
            {
                "search_maintenance_knowledge",
                "prepare_work_order",
                "begin_work_order_readback",
                "confirm_work_order",
                "cancel_work_order",
            }.issubset(names)
        )

    def test_tool_workflow_requires_playback_boundary_before_execution(self):
        knowledge = agent_tools.search_maintenance_knowledge(
            "Line 3 ke compressor mein pressure drop ho raha hai",
            "COMP-L3-01",
            "LINE-3",
        )
        self.assertEqual(knowledge["grounding_status"], "LOCAL_SYNTHETIC_FALLBACK_ONLY")
        source_ids = [result["document_id"] for result in knowledge["results"]]

        proposal = agent_tools.prepare_work_order(
            "COMP-L3-01",
            "LINE-3",
            "Compressor pressure drop reported",
            "Qualified maintenance inspection",
            "high",
            self.context,
            source_ids[:2],
            "Please create a maintenance work order for this compressor issue.",
        )
        pending_id = proposal["action"]["pending_action_id"]
        readback = agent_tools.begin_work_order_readback(pending_id, self.context)
        self.assertEqual(readback["status"], "READBACK_IN_PROGRESS")

        blocked = agent_tools.confirm_work_order(pending_id, "Haan, confirm karo", self.context)
        self.assertEqual(blocked["status"], "NOT_EXECUTED")
        self.assertEqual(agent_tools.get_work_order_service().count_work_orders(), 0)

        action = agent_tools.get_work_order_service().get_pending(
            pending_id,
            session_id=self.context.session.id,
        )
        completed = agent_tools.complete_readback_after_playback(
            pending_id,
            self.context.session.id,
            readback["readback_text"],
            action.readback_completion_token,
        )
        self.assertEqual(completed["status"], "AWAITING_CONFIRMATION")

        self.record_utterance("Haan, confirm karo")
        result = agent_tools.confirm_work_order(pending_id, "Haan, confirm karo", self.context)
        self.assertEqual(result["status"], "EXECUTED")
        self.assertEqual(agent_tools.get_work_order_service().count_work_orders(), 1)

    def test_retrieval_audit_and_document_ids_flow_into_proposal(self):
        knowledge = agent_tools.search_maintenance_knowledge(
            "Line 3 ke compressor mein pressure drop ho raha hai",
            "COMP-L3-01",
            "LINE-3",
            self.context,
        )
        self.assertEqual(knowledge["retrieval_provider"], "LOCAL_SYNTHETIC")
        self.assertTrue(knowledge["retrieval_duration_ms"] >= 0)
        self.assertTrue(knowledge["results"])
        self.assertEqual(
            self.context.state["plantpulse_last_retrieval"]["document_ids"],
            [result["document_id"] for result in knowledge["results"]],
        )
        audits = agent_tools._retrieval_database.retrievals_for_session("adk-session-1")
        self.assertEqual(len(audits), 1)
        self.assertEqual(audits[0]["retrieval_provider"], "LOCAL_SYNTHETIC")
        self.assertEqual(audits[0]["document_ids"], self.context.state["plantpulse_last_retrieval"]["document_ids"])

        proposal = agent_tools.prepare_work_order(
            "COMP-L3-01",
            "LINE-3",
            "Compressor pressure drop reported",
            "Qualified maintenance inspection",
            "high",
            self.context,
            None,
            "Please create a maintenance work order for this compressor issue.",
        )
        self.assertEqual(proposal["status"], "PENDING_CONFIRMATION")
        self.assertEqual(
            proposal["action"]["supporting_document_ids"],
            self.context.state["plantpulse_last_retrieval"]["document_ids"],
        )

    def test_unknown_equipment_requires_clarification_without_persisting(self):
        proposal = agent_tools.prepare_work_order(
            "123",
            "LINE-3",
            "Compressor pressure drop reported",
            "Qualified maintenance inspection",
            "high",
            self.context,
        )
        self.assertEqual(proposal["status"], "EQUIPMENT_CLARIFICATION_REQUIRED")
        self.assertEqual(agent_tools.get_work_order_service().count_work_orders(), 0)

    def test_unknown_citation_is_rejected_before_pending_proposal(self):
        proposal = agent_tools.prepare_work_order(
            "COMP-L3-01",
            "LINE-3",
            "Compressor pressure drop reported",
            "Qualified maintenance inspection",
            "high",
            self.context,
            ["INVENTED-DOCUMENT-ID"],
            "Please create a maintenance work order for this compressor issue.",
        )
        self.assertEqual(proposal["status"], "CITATION_VALIDATION_REQUIRED")
        self.assertEqual(agent_tools.get_work_order_service().count_work_orders(), 0)

    def test_uncertain_fault_does_not_prepare_proposal(self):
        proposal = agent_tools.prepare_work_order(
            "COMP-L3-01",
            "LINE-3",
            "pressure job in",
            "Qualified maintenance inspection",
            "high",
            self.context,
            None,
            "Please create a maintenance work order for this issue.",
        )
        self.assertEqual(proposal["status"], "FAULT_CLARIFICATION_REQUIRED")
        self.assertEqual(agent_tools.get_work_order_service().count_work_orders(), 0)

    def test_equipment_question_without_explicit_work_order_request_does_not_prepare(self):
        proposal = agent_tools.prepare_work_order(
            "COMP-L3-01",
            "LINE-3",
            "Compressor pressure drop reported",
            "Qualified maintenance inspection",
            "high",
            self.context,
            None,
            "What should I do about this issue?",
        )
        self.assertEqual(proposal["status"], "WORK_ORDER_REQUEST_CLARIFICATION_REQUIRED")
        self.assertEqual(agent_tools.get_work_order_service().count_work_orders(), 0)

    def test_valid_retrieval_ids_are_persisted_on_created_work_order(self):
        knowledge = agent_tools.search_maintenance_knowledge(
            "Line 3 compressor pressure drop",
            "COMP-L3-01",
            "LINE-3",
            self.context,
        )
        source_ids = [result["document_id"] for result in knowledge["results"][:2]]
        proposal = agent_tools.prepare_work_order(
            "COMP-L3-01",
            "LINE-3",
            "Compressor pressure drop reported",
            "Qualified maintenance inspection",
            "high",
            self.context,
            source_ids,
            "Please create a maintenance work order for this compressor issue.",
        )
        pending_id = proposal["action"]["pending_action_id"]
        readback = agent_tools.begin_work_order_readback(pending_id, self.context)
        pending = agent_tools.get_work_order_service().get_pending(
            pending_id,
            session_id=self.context.session.id,
        )
        completed = agent_tools.complete_readback_after_playback(
            pending_id,
            self.context.session.id,
            readback["readback_text"],
            pending.readback_completion_token,
        )
        self.assertEqual(completed["status"], "AWAITING_CONFIRMATION")
        self.record_utterance("Confirm")
        result = agent_tools.confirm_work_order(pending_id, "Confirm", self.context)
        self.assertEqual(result["status"], "EXECUTED")
        persisted = agent_tools.get_work_order_service().get_work_order(result["work_order_id"])
        self.assertEqual(persisted["source_document_ids"], json.dumps(source_ids))

    def test_interrupted_readback_returns_to_proposed(self):
        proposal = agent_tools.prepare_work_order(
            "COMP-L3-01",
            "LINE-3",
            "Compressor pressure drop reported",
            "Qualified maintenance inspection",
            "high",
            self.context,
            None,
            "Please create a maintenance work order for this compressor issue.",
        )
        pending_id = proposal["action"]["pending_action_id"]
        agent_tools.begin_work_order_readback(pending_id, self.context)
        reset = agent_tools.invalidate_readback_after_interrupt(
            pending_id,
            self.context.session.id,
        )
        self.assertEqual(reset["status"], "PROPOSED")
        self.assertEqual(agent_tools.get_work_order_service().count_work_orders(), 0)


if __name__ == "__main__":
    unittest.main()
