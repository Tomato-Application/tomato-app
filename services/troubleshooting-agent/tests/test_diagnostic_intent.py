import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import diagnostic_intent


class DiagnosticIntentTests(unittest.TestCase):
    def test_exact_pod_logs_request_routes_to_logs_tool(self):
        self.assertEqual(
            diagnostic_intent("fetch the logs of this pod jaeger-7d65d6fcc8-jrxgv under tracing namespace"),
            ("get_pod_logs", {"namespace": "tracing", "pod": "jaeger-7d65d6fcc8-jrxgv", "tail_lines": 200}),
        )

    def test_namespace_pod_count_still_routes_to_summary(self):
        self.assertEqual(
            diagnostic_intent("how many pods are running in cluster under velero namespace"),
            ("get_namespace_pod_summary", {"namespace": "velero"}),
        )

    def test_pod_listing_still_routes_to_list(self):
        self.assertEqual(
            diagnostic_intent("show pods in tracing namespace"),
            ("list_namespace_pods", {"namespace": "tracing"}),
        )


if __name__ == "__main__":
    unittest.main()
