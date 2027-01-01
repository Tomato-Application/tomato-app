import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import diagnostic_intent


class DiagnosticIntentTests(unittest.TestCase):
    def test_pod_logs_are_generic_across_pods_namespaces_and_phrasings(self):
        cases = [
            ("fetch the logs of this pod jaeger-7d65d6fcc8-jrxgv under tracing namespace", "jaeger-7d65d6fcc8-jrxgv", "tracing"),
            ("fetch the logs of this pod node-agent-fkfcw under velero namespace", "node-agent-fkfcw", "velero"),
            ("get logs for pod api-7c9d8f in namespace payments", "api-7c9d8f", "payments"),
            ("show me pod worker-0 logs in batch-jobs namespace", "worker-0", "batch-jobs"),
            ("fetch logs of redis-master-1 in cache namespace", "redis-master-1", "cache"),
            ("show me logs from the pod nginx-0 in the web namespace", "nginx-0", "web"),
            ("retrieve logs for this pod api-7c9d8f under payments namespace", "api-7c9d8f", "payments"),
        ]
        for prompt, pod, namespace in cases:
            with self.subTest(prompt=prompt):
                self.assertEqual(
                    diagnostic_intent(prompt),
                    ("get_pod_logs", {"namespace": namespace, "pod": pod, "tail_lines": 200}),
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
