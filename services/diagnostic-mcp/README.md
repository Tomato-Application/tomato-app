# Tomato Diagnostic MCP

Internal, read-only Model Context Protocol server for live Kubernetes diagnostics. It implements the stateless Streamable HTTP JSON-RPC request path at `POST /mcp`, including initialize, tools/list and tools/call.

## Tools

- `get_cluster_node_summary`: total, Ready and not-Ready node counts.
- `get_namespace_pod_summary`: pod count and counts grouped by phase for a namespace.
- `list_namespace_pods`: up to 100 pod names, phases and node placements.
- `get_pod_logs`: recent logs for one pod, optional container selection; capped at 2,000 lines and 64 KiB.

Only Kubernetes GET requests are issued. The server uses the projected service-account token and cluster CA; it does not accept credentials from callers. It must run with the dedicated `tomato-troubleshooter` service account and the existing read-only ClusterRole. Keep the service ClusterIP-only and allow callers only from the troubleshooting-agent workload.

## Validation

Run `python -m unittest discover -s tests -v`. The server exposes `/healthz` and `/readyz`; MCP clients use `/mcp`. Diagnostic requests propagate an `X-Request-ID`; Kubernetes API failures log that ID, the exception class and HTTP status (when available), without logging credentials or returned log content.
