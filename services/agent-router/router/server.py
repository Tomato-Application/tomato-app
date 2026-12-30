from __future__ import annotations

import json
import logging
import os
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Status, StatusCode

BEDROCK_REGION = "us-west-2"
PRIMARY_MODEL_ID = "openai.gpt-oss-120b-1:0"
FALLBACK_MODEL_ID = "anthropic.claude-3-5-haiku-20241022-v1:0"
MODEL_ALIAS = "tomato-troubleshooter"
TRANSIENT_ERROR_CODES = {
    "ThrottlingException",
    "ServiceUnavailableException",
    "InternalServerException",
    "ModelTimeoutException",
    "ModelNotReadyException",
}
MAX_BODY_BYTES = 64 * 1024
MAX_OUTPUT_TOKENS = 4096
DEFAULT_OUTPUT_TOKENS = 1024

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(message)s",
)
logger = logging.getLogger("tomato.agent_router")
tracer = trace.get_tracer("tomato.agent_router")


def configure_telemetry() -> None:
    """Enable metadata-only OTLP tracing when Langfuse credentials are configured."""
    global tracer
    project_id = os.getenv("LANGFUSE_PROJECT_ID")
    secret_key = os.getenv("LANGFUSE_SECRET_KEY")
    if not project_id or not secret_key:
        logger.warning("Langfuse tracing disabled: required credentials are not configured")
        return
    endpoint = os.getenv("LANGFUSE_OTEL_ENDPOINT", "http://langfuse-web.langfuse.svc.cluster.local:3000/api/public/otel/v1/traces")
    exporter = OTLPSpanExporter(endpoint=endpoint, headers={
        "Authorization": f"Bearer {secret_key}",
        "langfuse-project-id": project_id,
        "x-langfuse-ingestion-version": "4",
    }, timeout=5)
    provider = TracerProvider(resource=Resource.create({
        "service.name": "tomato-agent-router",
        "deployment.environment.name": os.getenv("DEPLOYMENT_ENVIRONMENT", "dev"),
    }))
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    tracer = trace.get_tracer("tomato.agent_router")
    log_event("langfuse_tracing_enabled", endpoint=endpoint, service="tomato-agent-router")


def log_event(event: str, **fields: Any) -> None:
    logger.info(json.dumps({"event": event, **fields}, separators=(",", ":")))


def parse_chat_request(payload: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    if not isinstance(payload, dict):
        raise ValueError("Request body must be a JSON object.")

    if payload.get("model") != MODEL_ALIAS:
        raise ValueError(f"model must be '{MODEL_ALIAS}'.")

    if payload.get("stream", False) is not False:
        raise ValueError("Streaming responses are not supported.")

    raw_messages = payload.get("messages")
    if not isinstance(raw_messages, list) or not raw_messages:
        raise ValueError("messages must be a non-empty array.")

    system: list[dict[str, Any]] = []
    messages: list[dict[str, Any]] = []
    has_user_message = False

    for item in raw_messages:
        if not isinstance(item, dict):
            raise ValueError("Each message must be an object.")
        role = item.get("role")
        content = item.get("content")
        if role not in {"system", "user", "assistant"}:
            raise ValueError("Only system, user and assistant roles are supported.")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("Message content must be a non-empty text string.")

        if role == "system":
            system.append({"text": content})
        else:
            messages.append({"role": role, "content": [{"text": content}]})
            has_user_message = has_user_message or role == "user"

    if not has_user_message:
        raise ValueError("At least one user message is required.")

    max_tokens = payload.get("max_tokens", DEFAULT_OUTPUT_TOKENS)
    if isinstance(max_tokens, bool) or not isinstance(max_tokens, int):
        raise ValueError("max_tokens must be an integer.")
    if not 1 <= max_tokens <= MAX_OUTPUT_TOKENS:
        raise ValueError(f"max_tokens must be between 1 and {MAX_OUTPUT_TOKENS}.")

    return system, messages, max_tokens


def extract_text(response: dict[str, Any]) -> str:
    message = response.get("output", {}).get("message", {})
    content = message.get("content", [])
    text_parts = [
        part["text"]
        for part in content
        if isinstance(part, dict) and isinstance(part.get("text"), str)
    ]
    result = "".join(text_parts).strip()
    if not result:
        raise RuntimeError("Bedrock returned no text content.")
    return result


def openai_response(
    *,
    request_id: str,
    content: str,
    usage: dict[str, Any],
    finish_reason: str,
) -> dict[str, Any]:
    input_tokens = int(usage.get("inputTokens", 0))
    output_tokens = int(usage.get("outputTokens", 0))
    return {
        "id": f"chatcmpl-{request_id}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": MODEL_ALIAS,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": finish_reason,
            }
        ],
        "usage": {
            "prompt_tokens": input_tokens,
            "completion_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
        },
    }


class BedrockRouter:
    def __init__(self, client: Any):
        self.client = client

    def _invoke(
        self,
        model_id: str,
        system: list[dict[str, Any]],
        messages: list[dict[str, Any]],
        max_tokens: int,
    ) -> dict[str, Any]:
        request: dict[str, Any] = {
            "modelId": model_id,
            "messages": messages,
            "inferenceConfig": {"maxTokens": max_tokens},
        }
        if system:
            request["system"] = system
        return self.client.converse(**request)

    def complete(
        self,
        system: list[dict[str, Any]],
        messages: list[dict[str, Any]],
        max_tokens: int,
        request_id: str,
    ) -> dict[str, Any]:
        selected_model = "primary"
        with tracer.start_as_current_span("bedrock.chat.completion") as span:
            span.set_attribute("tomato.request.id", request_id)
            span.set_attribute("gen_ai.system", "aws.bedrock")
            span.set_attribute("gen_ai.request.model", PRIMARY_MODEL_ID)
            span.set_attribute("gen_ai.request.max_tokens", max_tokens)
            try:
                try:
                    response = self._invoke(PRIMARY_MODEL_ID, system, messages, max_tokens)
                except ClientError as error:
                    code = error.response.get("Error", {}).get("Code", "Unknown")
                    if code not in TRANSIENT_ERROR_CODES:
                        span.set_attribute("error.type", code)
                        span.set_status(Status(StatusCode.ERROR))
                        log_event("bedrock_request_failed", request_id=request_id, model=selected_model, error_code=code)
                        raise
                    selected_model = "fallback"
                    span.set_attribute("tomato.model.route", "fallback")
                    span.set_attribute("gen_ai.request.model", FALLBACK_MODEL_ID)
                    log_event("bedrock_fallback", request_id=request_id, reason=code, model=selected_model)
                    response = self._invoke(FALLBACK_MODEL_ID, system, messages, max_tokens)
                stop_reason = response.get("stopReason", "end_turn")
                finish_reason = "length" if stop_reason == "max_tokens" else "stop"
                usage = response.get("usage", {})
                result = openai_response(
                    request_id=request_id,
                    content=extract_text(response),
                    usage=usage,
                    finish_reason=finish_reason,
                )
                actual_model = FALLBACK_MODEL_ID if selected_model == "fallback" else PRIMARY_MODEL_ID
                span.set_attribute("gen_ai.response.model", actual_model)
                span.set_attribute("tomato.model.route", selected_model)
                span.set_attribute("gen_ai.usage.input_tokens", int(usage.get("inputTokens", 0)))
                span.set_attribute("gen_ai.usage.output_tokens", int(usage.get("outputTokens", 0)))
                log_event("bedrock_inference_succeeded", request_id=request_id, model=selected_model)
                return result
            except Exception as error:
                if span.status.status_code is not StatusCode.ERROR:
                    span.set_attribute("error.type", type(error).__name__)
                    span.set_status(Status(StatusCode.ERROR))
                raise


class RouterHandler(BaseHTTPRequestHandler):
    server_version = "TomatoAgentRouter"
    sys_version = ""

    @property
    def router(self) -> BedrockRouter:
        return self.server.router  # type: ignore[attr-defined]

    def _send_json(self, status: int, body: dict[str, Any]) -> None:
        encoded = json.dumps(body, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self) -> None:
        if self.path == "/healthz":
            self._send_json(200, {"status": "ok"})
            return
        if self.path == "/readyz":
            self._send_json(200, {"status": "ready", "region": BEDROCK_REGION})
            return
        self._send_json(404, {"error": {"message": "Not found", "type": "not_found"}})

    def do_POST(self) -> None:
        if self.path != "/v1/chat/completions":
            self._send_json(404, {"error": {"message": "Not found", "type": "not_found"}})
            return

        request_id = str(uuid.uuid4())
        content_length = self.headers.get("Content-Length")
        try:
            length = int(content_length or "0")
        except ValueError:
            self._send_json(400, {"error": {"message": "Invalid Content-Length", "type": "invalid_request_error"}})
            return

        if length < 1 or length > MAX_BODY_BYTES:
            self._send_json(413, {"error": {"message": "Request body must be between 1 byte and 64 KiB.", "type": "invalid_request_error"}})
            return

        if self.headers.get_content_type() != "application/json":
            self._send_json(415, {"error": {"message": "Content-Type must be application/json.", "type": "invalid_request_error"}})
            return

        try:
            payload = json.loads(self.rfile.read(length))
            system, messages, max_tokens = parse_chat_request(payload)
            with tracer.start_as_current_span("tomato.agent_router.request") as span:
                span.set_attribute("tomato.request.id", request_id)
                span.set_attribute("http.request.method", "POST")
                span.set_attribute("http.route", "/v1/chat/completions")
                result = self.router.complete(system, messages, max_tokens, request_id)
                span.set_attribute("http.response.status_code", 200)
            self._send_json(200, result)
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as error:
            self._send_json(400, {"error": {"message": str(error), "type": "invalid_request_error"}})
        except ClientError as error:
            code = error.response.get("Error", {}).get("Code", "Unknown")
            status = 503 if code in TRANSIENT_ERROR_CODES else 502
            log_event("bedrock_request_failed", request_id=request_id, error_code=code)
            self._send_json(status, {"error": {"message": "Model request failed.", "type": "upstream_error", "request_id": request_id}})
        except Exception:
            log_event("router_internal_error", request_id=request_id)
            self._send_json(502, {"error": {"message": "Model request failed.", "type": "upstream_error", "request_id": request_id}})

    def log_message(self, format_string: str, *args: Any) -> None:
        # Do not log request bodies, headers, or user prompts.
        log_event("http_access", path=self.path, status=args[0] if args else "unknown")


def main() -> None:
    client = boto3.client(
        "bedrock-runtime",
        region_name=BEDROCK_REGION,
        config=Config(retries={"total_max_attempts": 3, "mode": "standard"}),
    )
    configure_telemetry()
    server = ThreadingHTTPServer(("0.0.0.0", int(os.getenv("PORT", "8080"))), RouterHandler)
    server.router = BedrockRouter(client)  # type: ignore[attr-defined]
    log_event("router_started", region=BEDROCK_REGION, primary_model=PRIMARY_MODEL_ID, fallback_model=FALLBACK_MODEL_ID)
    server.serve_forever()


if __name__ == "__main__":
    main()
