import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import diagnostic_intent, format_diagnostic

class AgentIntentTests(unittest.TestCase):
    def test_node_count(self):
        self.assertEqual(diagnostic_intent("how many nodes in cluster"), ("get_cluster_node_summary", {}))
    def test_namespace_pod_count(self):
        self.assertEqual(diagnostic_intent("how many pods in velero namespace"), ("get_namespace_pod_summary", {"namespace": "velero"}))
    def test_namespace_pod_list(self):
        self.assertEqual(diagnostic_intent("list pods in velero namespace"), ("list_namespace_pods", {"namespace": "velero"}))
    def test_unmatched(self):
        self.assertIsNone(diagnostic_intent("explain Kubernetes deployments"))
    def test_node_format(self):
        self.assertEqual(format_diagnostic("get_cluster_node_summary", {"total_nodes": 3, "ready_nodes": 3, "not_ready_nodes": 0}), "Live cluster node status: 3 total, 3 Ready, 0 not Ready.")

if __name__ == "__main__":
    unittest.main()
