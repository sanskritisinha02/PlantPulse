import unittest
from pathlib import Path

from plantpulse_agent.tools.knowledge import (
    RETRIEVAL_MODE,
    known_document_ids,
    search_synthetic_knowledge,
    validate_equipment_identifier,
)


class SyntheticKnowledgeTests(unittest.TestCase):
    def test_hinglish_pressure_query_returns_current_sop_and_history(self):
        results = search_synthetic_knowledge(
            "Line 3 ke compressor mein pressure drop ho raha hai, kya karun?",
            equipment_id="COMP-L3-01",
            production_line="LINE-3",
        )
        ids = {result.document_id for result in results}
        self.assertIn("SOP-COMP-001", ids)
        self.assertIn(RETRIEVAL_MODE, {result.retrieval_mode for result in results})

    def test_results_have_citation_metadata_and_synthetic_reference(self):
        results = search_synthetic_knowledge("pehle bhi pressure issue hua tha", limit=3)
        self.assertTrue(results)
        for result in results:
            self.assertTrue(result.document_id)
            self.assertTrue(result.version)
            self.assertTrue(result.source_reference.startswith("synthetic://"))
            self.assertTrue(result.supporting_excerpt)

    def test_empty_query_has_no_results(self):
        self.assertEqual(search_synthetic_knowledge("  "), [])

    def test_equipment_line_conflict_requires_clarification(self):
        result = validate_equipment_identifier("COMP-L3-01", "LINE-2")
        self.assertFalse(result["valid"])
        self.assertEqual(result["reason"], "EQUIPMENT_LINE_CONFLICT")

    def test_catalog_ids_are_explicitly_available_for_citation_validation(self):
        self.assertIn("SOP-COMP-001", known_document_ids())


if __name__ == "__main__":
    unittest.main()
