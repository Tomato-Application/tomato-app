from __future__ import annotations

import json
import logging
import os
import ssl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

PORT = int(os.getenv("PORT", "8080"))
API_SERVER = os.getenv("KUBERNETES_SERVICE_HOST")
API_PORT = os.getenv("KUBERNETES_SERVICE_PORT_HTTPS", "443")
TOKEN_PATH = "/var/run/secrets/kubernetes.io/serviceaccount/token"
CA_PATH = "/var/run/secrets/kubernetes.io/serviceaccount/ca.crt"
MAX_BODY_BYTES = 16 * 1024
MAX_ITEMS = 100
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(), format="%(message)s")
logger = logging.getLogger("tomato.diagnostic_mcp")

TOOLS = [
    {"name": "get_cluster_node_summary", "description": "Return the current total and readiness counts for Kubernetes nodes.", "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "get_namespace_pod_summary", "description": "Return current pod counts by phase for one Kubernetes namespace.", "inputSchema": {"type": "object", "properties": {"namespace": {"type": "string", "minLength": 1, "maxLength": 63}}, "required": ["namespace"], "additionalProperties": False}},
    {"name": "list_namespace_pods", "description": "List pod names, phases and node placement in one Kubernetes namespace (maximum 100).", "inputSchema": {"type": "object", "properties": {"namespace": {"type": "string", "minLength": 1, "maxLength": 63}}, "required": ["namespace"], "additionalProperties": False}},
    {"name": "get_pod_logs", "description": "Read recent logs for one pod, capped at 2000 lines and 64 KiB; optionally select a container.", "inputSchema": {"type": "object", "properties": {"namespace": {"type": "string", "minLength": 1, "maxLength": 63}, "pod": {"type": "string", "minLength": 1, "maxLength": 253}, "container": {"type": "string", "minLength": 1, "maxLength": 253}, "tail_lines": {"type": "integer", "minimum": 1, "maximum": 2000}}, "required": ["namespace", "pod"], "additionalProperties": False}},
]

def api_get(path: str) -> dict[str, Any]:
    if not API_SERVER:
        raise RuntimeError("Kubernetes API service environment is unavailable")
    with open(TOKEN_PATH, encoding="utf-8") as token_file:
        token = token_file.read().strip()
    context = ssl.create_default_context(cafile=CA_PATH)
    request = Request(f"https://{API_SERVER}:{API_PORT}{path}", headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
    with urlopen(request, context=context, timeout=8) as response:
        data = response.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024:
        raise RuntimeError("Kubernetes API response exceeded the diagnostic limit")
    payload = json.loads(data)
    if not isinstance(payload, dict):
        raise RuntimeError("Unexpected Kubernetes API response")
    return payload

def run_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == "get_cluster_node_summary":
        items = api_get("/api/v1/nodes").get("items", [])
        ready = sum(1 for node in items if any(c.get("type") == "Ready" and c.get("status") == "True" for c in node.get("status", {}).get("conditions", [])))
        return {"total_nodes": len(items), "ready_nodes": ready, "not_ready_nodes": len(items) - ready}
    namespace = arguments.get("namespace")
    if not isinstance(namespace, str) or not namespace or len(namespace) > 63 or not all(c.isalnum() or c == "-" for c in namespace):
        raise ValueError("A valid Kubernetes namespace is required")
    if name == "get_pod_logs":
        pod = arguments.get("pod")
        container = arguments.get("container")
        tail_lines = arguments.get("tail_lines", 200)
        if not isinstance(pod, str) or not pod or len(pod) > 253 or not all(c.isalnum() or c in "-." for c in pod):
            raise ValueError("A valid pod name is required")
        if container is not None and (not isinstance(container, str) or not container or len(container) > 253):
            raise ValueError("A valid container name is required")
        if not isinstance(tail_lines, int) or isinstance(tail_lines, bool) or not 1 <= tail_lines <= 2000:
            raise ValueError("tail_lines must be between 1 and 2000")
        path = f"/api/v1/namespaces/{quote(namespace, safe='')}/pods/{quote(pod, safe='')}/log?tailLines={tail_lines}"
        if container:
            path += f"&container={quote(container, safe='')}"
        if not API_SERVER:
            raise RuntimeError("Kubernetes API service environment is unavailable")
        with open(TOKEN_PATH, encoding="utf-8") as token_file:
            token = token_file.read().strip()
        context = ssl.create_default_context(cafile=CA_PATH)
        request = Request(f"https://{API_SERVER}:{API_PORT}{path}", headers={"Authorization": f"Bearer {token}", "Accept": "text/plain"})
        with urlopen(request, context=context, timeout=8) as response:
            raw = response.read(65537)
        return {"namespace": namespace, "pod": pod, "tail_lines": tail_lines, "logs": raw[:65536].decode("utf-8", errors="replace"), "truncated": len(raw) > 65536}
    items = api_get(f"/api/v1/namespaces/{quote(namespace, safe='')}/pods").get("items", [])
    if name == "get_namespace_pod_summary":
        phases: dict[str, int] = {}
        for pod in items:
            phase = pod.get("status", {}).get("phase", "Unknown")
            phases[phase] = phases.get(phase, 0) + 1
        return {"namespace": namespace, "total_pods": len(items), "by_phase": phases}
    if name == "list_namespace_pods":
        return {"namespace": namespace, "returned": min(len(items), MAX_ITEMS), "total_pods": len(items), "pods": [{"name": p.get("metadata", {}).get("name", ""), "phase": p.get("status", {}).get("phase", "Unknown"), "node": p.get("spec", {}).get("nodeName")} for p in items[:MAX_ITEMS]]}
    raise ValueError("Unknown diagnostic tool")

class Handler(BaseHTTPRequestHandler):
    server_version = "TomatoDiagnosticMCP"
    sys_version = ""
    def send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self) -> None:
        if self.path in {"/healthz", "/readyz"}:
            self.send_json(200, {"status": "ok"})
        else:
            self.send_json(404, {"error": "not_found"})
    def do_POST(self) -> None:
        if self.path != "/mcp":
            self.send_json(404, {"error": "not_found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 1 or length > MAX_BODY_BYTES:
                raise ValueError("invalid_content_length")
            message = json.loads(self.rfile.read(length))
            if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
                raise ValueError("invalid_jsonrpc")
            method, request_id = message.get("method"), message.get("id")
            if method == "notifications/initialized":
                self.send_response(202); self.send_header("Content-Length", "0"); self.end_headers(); return
            if method == "initialize":
                result = {"protocolVersion": "2025-03-26", "capabilities": {"tools": {}}, "serverInfo": {"name": "tomato-diagnostic-mcp", "version": "0.1.0"}}
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                params = message.get("params", {})
                if not isinstance(params, dict) or not isinstance(params.get("arguments", {}), dict):
                    raise ValueError("invalid_tool_arguments")
                value = run_tool(params.get("name", ""), params.get("arguments", {}))
                result = {"content": [{"type": "text", "text": json.dumps(value, separators=(",", ":"))}], "structuredContent": value, "isError": False}
            else:
                self.send_json(200, {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32601, "message": "Method not found"}}); return
            self.send_json(200, {"jsonrpc": "2.0", "id": request_id, "result": result})
        except (ValueError, json.JSONDecodeError) as error:
            self.send_json(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": str(error)}})
        except (HTTPError, URLError, OSError, RuntimeError) as error:
            request_id = self.headers.get("X-Request-ID") or "unavailable"
            logger.warning(json.dumps({
                "event": "kubernetes_diagnostic_failed",
                "request_id": request_id,
                "error_type": type(error).__name__,
                "http_status": error.code if isinstance(error, HTTPError) else None,
            }))
            self.send_json(503, {"jsonrpc": "2.0", "id": None, "error": {"code": -32000, "message": "Kubernetes diagnostic query failed"}})
    def log_message(self, *_: Any) -> None:
        return

if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
