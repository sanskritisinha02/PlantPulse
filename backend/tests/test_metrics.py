import tempfile
import unittest
from pathlib import Path

from plantpulse_agent.services.database import Database


class SessionMetricsTests(unittest.TestCase):
    def test_metrics_preserve_observed_values_and_missing_values(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Database(Path(directory) / "metrics.db")
            database.initialize()
            recorded = database.record_session_metrics(
                session_id="session-1",
                recorded_at="2026-12-06T10:00:00+00:00",
                first_audio_ms=812.5,
                retrieval_ms=1.2,
                readback_ms=None,
                confirmation_to_work_order_ms=None,
                total_task_ms=None,
                citation_correctness=None,
                task_success=False,
                confirmation_safety="AMBIGUOUS_REJECTED",
                speech_recognition_observation="Not assessed",
                background_noise_condition="quiet",
                estimated_cost_usd=None,
                notes="Partial run; no work order executed.",
            )
            metrics = database.metrics_for_session("session-1")
            self.assertEqual(len(metrics), 1)
            self.assertEqual(metrics[0]["metric_id"], recorded["metric_id"])
            self.assertEqual(metrics[0]["first_audio_ms"], 812.5)
            self.assertIsNone(metrics[0]["readback_ms"])
            self.assertEqual(metrics[0]["task_success"], 0)


if __name__ == "__main__":
    unittest.main()
