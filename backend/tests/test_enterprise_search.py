import unittest
import json
from types import SimpleNamespace

from google.cloud import discoveryengine_v1 as discoveryengine

from plantpulse_agent.services.enterprise_search import (
    _citation_results,
    _search_result_to_citation,
)


class EnterpriseCitationParsingTests(unittest.TestCase):
    def test_current_streamassist_citation_and_grounding_reference_shape(self):
        payload = {
            "answer": {
                "replies": [
                    {
                        "groundedContent": {
                            "content": {"text": "Record the indication and request inspection."},
                            "citationMetadata": {
                                "citations": [
                                    {
                                        "uri": "synthetic://plantpulse/knowledge/SOP-COMP-001",
                                        "title": "Compressor Pressure-Drop Troubleshooting SOP",
                                    }
                                ]
                            },
                            "textGroundingMetadata": {
                                "references": [
                                    {
                                        "content": "Record the displayed indication and active alarm.",
                                        "documentMetadata": {
                                            "uri": "synthetic://plantpulse/knowledge/SOP-COMP-001",
                                            "title": "Compressor Pressure-Drop Troubleshooting SOP",
                                        },
                                    }
                                ]
                            },
                        }
                    }
                ]
            }
        }

        results = _citation_results(payload)

        self.assertEqual(len(results), 2)
        self.assertTrue(all(item["document_id"] == "SOP-COMP-001" for item in results))
        self.assertTrue(all(item["version"] == "2.0" for item in results))
        self.assertEqual(
            results[1]["supporting_excerpt"],
            "Record the displayed indication and active alarm.",
        )
        self.assertTrue(
            all(item["retrieval_mode"] == "GEMINI_ENTERPRISE_STREAMASSIST" for item in results)
        )

    def test_current_reference_resource_name_provides_document_id(self):
        payload = {
            "answer": {
                "replies": [
                    {
                        "groundedContent": {
                            "textGroundingMetadata": {
                                "references": [
                                    {
                                        "content": "A qualified inspection is required.",
                                        "documentMetadata": {
                                            "document": (
                                                "projects/92954182657/locations/global/collections/"
                                                "default_collection/dataStores/plantpulse-maintenance-knowledge/"
                                                "branches/0/documents/SOP-SAFETY-001"
                                            )
                                        },
                                    }
                                ]
                            }
                        }
                    }
                ]
            }
        }

        results = _citation_results(payload)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["document_id"], "SOP-SAFETY-001")
        self.assertEqual(results[0]["supporting_excerpt"], "A qualified inspection is required.")

    def test_legacy_direct_citations_remain_supported(self):
        payload = {
            "answer": {
                "replies": [
                    {
                        "groundedContent": {
                            "citations": [
                                {
                                    "documentId": "HIST-2026-014",
                                    "title": "Historical Line 3 Compressor Pressure-Drop Incident",
                                    "sourceReference": "synthetic://plantpulse/knowledge/HIST-2026-014",
                                    "snippet": "A qualified inspection was requested.",
                                }
                            ]
                        }
                    }
                ]
            }
        }

        results = _citation_results(payload)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["document_id"], "HIST-2026-014")
        self.assertEqual(results[0]["supporting_excerpt"], "A qualified inspection was requested.")

    def test_direct_search_document_payload_preserves_verified_metadata(self):
        document = discoveryengine.Document(
            id="SOP-COMP-001",
            json_data=json.dumps(
                {
                    "document_id": "SOP-COMP-001",
                    "title": "Compressor Pressure-Drop Troubleshooting SOP",
                    "version": "2.0",
                    "approval_status": "APPROVED_SYNTHETIC",
                    "equipment_id": "COMP-L3-01",
                    "production_line": "LINE-3",
                    "document_type": "safety_critical_sop",
                    "source_reference": "synthetic://plantpulse/knowledge/SOP-COMP-001",
                    "content": "Record the line, displayed indication, and active alarm.",
                }
            ),
        )
        search_result = SimpleNamespace(id="SOP-COMP-001", document=document)

        result = _search_result_to_citation(search_result, {})

        self.assertIsNotNone(result)
        self.assertEqual(result["document_id"], "SOP-COMP-001")
        self.assertEqual(result["version"], "2.0")
        self.assertEqual(result["equipment_id"], "COMP-L3-01")
        self.assertEqual(result["source_reference"], "synthetic://plantpulse/knowledge/SOP-COMP-001")
        self.assertEqual(
            result["supporting_excerpt"],
            "Record the line, displayed indication, and active alarm.",
        )


if __name__ == "__main__":
    unittest.main()
