from __future__ import annotations

import json
import logging
import os
import re
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

PORT = int(os.getenv("PORT", "8080"))
DIAGNOSTIC_MCP_URL = os.getenv("DIAGNOSTIC_MCP_URL", "http://tomato-diagnostic-mcp.agent.svc.cluster.local:8080/mcp")
ROUTER_URL = os.getenv("AGENT_ROUTER_URL", "http://tomato-agent-router.agent.svc.cluster.local:8080/v1/chat/completions")
MAX_BODY_BYTES = 64 * 1024
logging.basicConfig(level=os.getenv('LOG_LEVEL', 'INFO').upper(), format='%(message)s')
logger = logging.getLogger('tomato.troubleshooting_agent')
SYSTEM_PROMPT = (
    "You are the Tomato infrastructure assistant. You do not have live Kubernetes access in this fallback mode. "
    "Never invent cluster names, node counts, pod counts, events, or resource state. If a question requires live "
    "cluster data and no diagnostic result is provided, say that the requested diagnostic is not supported yet."
)

def mcp_call(name: str, arguments: dict[str, Any], request_id: str) -> dict[str, Any]:
    def post(message: dict[str, Any]) -> dict[str, Any]:
        request = Request(DIAGNOSTIC_MCP_URL, data=json.dumps(message).encode(), headers={"Content-Type": "application/json", "Accept": "application/json", "X-Request-ID": request_id}, method="POST")
        with urlopen(request, timeout=12) as response:
            raw = response.read(256 * 1024)
        if not raw:
            return {}
        payload = json.loads(raw)
        if "error" in payload:
            raise RuntimeError("Diagnostic MCP returned an error")
        return payload.get("result", {})
    post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "tomato-troubleshooting-agent", "version": "0.1.0"}}})
    post({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
    result = post({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
    structured = result.get("structuredContent")
    if not isinstance(structured, dict):
        raise RuntimeError("Diagnostic MCP response was invalid")
    return structured

def diagnostic_intent(prompt: str) -> tuple[str, dict[str, Any]] | None:
    normalized = prompt.lower().strip()
    if re.search(r"\b(how many|count|number of)\b.*\bnodes?\b|\bnodes?\s+(in|across)\s+(the\s+)?cluster\b", normalized):
        return "get_cluster_node_summary", {}

    # Match common natural-language forms while extracting arbitrary pod and namespace names.
    # Examples:
    #   logs for pod <pod> in namespace <namespace>
    #   logs of this pod <pod> under <namespace> namespace
    #   pod <pod> logs in <namespace> namespace
    pod_name = r"(?P<pod>[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?)"
    namespace_name = r"(?P<namespace>[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)"
    pod_determiner = r"(?:(?:this|that|the)\s+)?"
    log_patterns = (
        rf"\blogs?\b.*?\bpod\s+{pod_determiner}{pod_name}\b.*?\b(?:in|within|under|from)\s+(?:the\s+)?namespace\s+{namespace_name}\b",
        rf"\blogs?\b.*?\bpod\s+{pod_determiner}{pod_name}\b.*?\b(?:in|within|under|from)\s+(?:the\s+)?{namespace_name}\s+namespace\b",
        rf"\bpod\s+{pod_determiner}{pod_name}\b.*?\blogs?\b.*?\b(?:in|within|under|from)\s+(?:the\s+)?namespace\s+{namespace_name}\b",
        rf"\bpod\s+{pod_determiner}{pod_name}\b.*?\blogs?\b.*?\b(?:in|within|under|from)\s+(?:the\s+)?{namespace_name}\s+namespace\b",
        rf"\blogs?\s+(?:for|of|from)\s+{pod_name}\s+(?:in|within|under|from)\s+(?:the\s+)?namespace\s+{namespace_name}\b",
        rf"\blogs?\s+(?:for|of|from)\s+{pod_name}\s+(?:in|within|under|from)\s+(?:the\s+)?{namespace_name}\s+namespace\b",
    )
    for pattern in log_patterns:
        match = re.search(pattern, normalized)
        if match:
            return "get_pod_logs", {
                "namespace": match.group("namespace"),
                "pod": match.group("pod"),
                "tail_lines": 200,
            }

    namespace = re.search(r"\bpods?\b.*\b(?:in|within|under)\s+(?:the\s+)?([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)\s+namespace\b", normalized)
    if not namespace:
        namespace = re.search(r"\b(?:in|within)\s+(?:the\s+)?([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)\s+namespace\b.*\bpods?\b", normalized)
    if namespace:
        if re.search(r"\b(list|show|which|names)\b", normalized):
            return "list_namespace_pods", {"namespace": namespace.group(1)}
        return "get_namespace_pod_summary", {"namespace": namespace.group(1)}
    return None

def format_diagnostic(name: str, result: dict[str, Any]) -> str:
    if name == "get_cluster_node_summary":
        return f"Live cluster node status: {result['total_nodes']} total, {result['ready_nodes']} Ready, {result['not_ready_nodes']} not Ready."
    if name == "get_pod_logs":
        lines = result.get("logs", "").rstrip()
        suffix = " (truncated at 64 KiB)" if result.get("truncated") else ""
        return f"Logs for pod '{result['pod']}' in namespace '{result['namespace']}' (last {result['tail_lines']} lines){suffix}:\n{lines or '<no log output>'}"
    if name == "get_namespace_pod_summary":
        phases = result.get("by_phase", {})
        breakdown = ", ".join(f"{key}: {value}" for key, value in sorted(phases.items())) or "no pods"
        return f"Live pod status for namespace '{result['namespace']}': {result['total_pods']} total ({breakdown})."
    pods = result.get("pods", [])
    lines = [f"Live pods in namespace '{result['namespace']}' ({result['total_pods']} total; showing {len(pods)}):"]
    lines.extend(f"- {pod['name']}: {pod['phase']}, node={pod.get('node') or 'not scheduled'}" for pod in pods)
    return "\n".join(lines)

def router_fallback(payload: dict[str, Any]) -> dict[str, Any]:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + payload["messages"]
    body = json.dumps({"model": "tomato-troubleshooter", "messages": messages, "stream": False, "max_tokens": 1024}).encode()
    request = Request(ROUTER_URL, data=body, headers={"Content-Type": "application/json", "Accept": "application/json"}, method="POST")
    with urlopen(request, timeout=60) as response:
        return json.loads(response.read(MAX_BODY_BYTES + 1))

def completion(content: str) -> dict[str, Any]:
    return {"id": f"chatcmpl-{uuid.uuid4()}", "object": "chat.completion", "model": "tomato-troubleshooter", "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}]}

class Handler(BaseHTTPRequestHandler):
    server_version = "TomatoTroubleshootingAgent"
    sys_version = ""
    def send_json(self, status: int, body: dict[str, Any]) -> None:
        data = json.dumps(body, separators=(",", ":")).encode()
        self.send_response(status); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(data))); self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(data)
    def do_GET(self) -> None:
        if self.path in {"/healthz", "/readyz"}: self.send_json(200, {"status": "ok"})
        else: self.send_json(404, {"error": {"type": "not_found", "message": "Not found"}})
    def do_POST(self) -> None:
        if self.path != "/v1/chat/completions": self.send_json(404, {"error": {"type": "not_found", "message": "Not found"}}); return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= MAX_BODY_BYTES: raise ValueError("invalid_body_size")
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError("invalid_chat_request")
            messages = payload.get("messages")
            if payload.get("model") != "tomato-troubleshooter" or payload.get("stream", False) is not False or not isinstance(messages, list) or not messages:
                raise ValueError("invalid_chat_request")
            last_user = next((m.get("content") for m in reversed(messages) if isinstance(m, dict) and m.get("role") == "user" and isinstance(m.get("content"), str)), None)
            if not last_user: raise ValueError("user_message_required")
            request_id = self.headers.get("X-Request-ID") or str(uuid.uuid4())
            stage = "intent_detection"
            intent = diagnostic_intent(last_user)
            if intent:
                name, arguments = intent
                stage = "diagnostic_mcp"
                result = mcp_call(name, arguments, request_id)
                self.send_json(200, completion(format_diagnostic(name, result)))
                return
            # Avoid presenting model-generated guesses as live infrastructure observations.
            if re.search(r"\b(cluster|node|pod|namespace|deployment|daemonset|statefulset|event|kubernetes|eks)\b", last_user, re.I):
                self.send_json(200, completion("I can't safely answer that live-cluster question yet. Supported live diagnostics currently include cluster node counts, pod counts or listings for a named namespace, and recent logs for a named pod."))
                return
            stage = "agent_router"
            self.send_json(200, router_fallback(payload))
        except (ValueError, json.JSONDecodeError):
            self.send_json(400, {"error": {"type": "invalid_request_error", "message": "Invalid chat request"}})
        except (HTTPError, URLError, TimeoutError, OSError, RuntimeError, KeyError) as error:
            request_id = self.headers.get("X-Request-ID") or "unavailable"
            logger.exception(json.dumps({"event": "upstream_call_failed", "request_id": request_id, "stage": locals().get("stage", "request_processing"), "error_type": type(error).__name__}))
            self.send_json(502, {"error": {"type": "diagnostic_error", "message": "Live diagnostic request failed. Check the troubleshooting-agent and Diagnostic MCP logs using the request ID.", "request_id": request_id, "stage": locals().get("stage", "request_processing")}})
    def log_message(self, *_: Any) -> None:
        return

if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
