from __future__ import annotations

import json
import logging
import os
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import jwt
from jwt import PyJWKClient

MAX_BODY_BYTES = 64 * 1024
MAX_TOKEN_BYTES = 16 * 1024
UPSTREAM_TIMEOUT_SECONDS = 60
ISSUER = os.environ.get(
    "COGNITO_ISSUER",
    "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_NYqK3xkbc",
)
CLIENT_ID = os.environ.get("COGNITO_CLIENT_ID", "70i98b1livtbqacffbfodvf4ml")
FEDERATED_PROVIDER = os.environ.get("COGNITO_IDENTITY_PROVIDER", "TomatoIdentityCenter")
FEDERATED_GROUP = os.environ.get(
    "COGNITO_FEDERATED_GROUP",
    "us-east-1_NYqK3xkbc_TomatoIdentityCenter",
)
AGENT_URL = os.environ.get(
    "TROUBLESHOOTING_AGENT_URL",
    "http://tomato-troubleshooting-agent.agent.svc.cluster.local:8080/v1/chat/completions",
)
JWKS_URL = f"{ISSUER.rstrip('/')}/.well-known/jwks.json"

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(), format="%(message)s")
logger = logging.getLogger("tomato.agent_gateway")
_jwks_client: PyJWKClient | None = None


def log_event(event: str, **fields: Any) -> None:
    logger.info(json.dumps({"event": event, **fields}, separators=(",", ":")))


def jwks_client() -> PyJWKClient:
    global _jwks_client
    if _jwks_client is None:
        _jwks_client = PyJWKClient(JWKS_URL, cache_keys=True, lifespan=3600, timeout=5)
    return _jwks_client


def verify_admin_token(token: str) -> dict[str, Any]:
    if not token or len(token.encode("utf-8")) > MAX_TOKEN_BYTES:
        raise ValueError("invalid_token")
    signing_key = jwks_client().get_signing_key_from_jwt(token)
    claims = jwt.decode(
        token,
        signing_key.key,
        algorithms=["RS256"],
        issuer=ISSUER,
        audience=CLIENT_ID,
        options={"require": ["exp", "iat", "iss", "aud", "token_use", "sub"]},
        leeway=30,
    )
    if claims.get("token_use") != "id":
        raise ValueError("invalid_token_use")

    groups = claims.get("cognito:groups", [])
    if not isinstance(groups, list) or FEDERATED_GROUP not in groups:
        raise PermissionError("not_authorized")

    identities = claims.get("identities", [])
    if not isinstance(identities, list) or not any(
        isinstance(identity, dict)
        and identity.get("providerName") == FEDERATED_PROVIDER
        and identity.get("providerType") == "SAML"
        for identity in identities
    ):
        raise PermissionError("not_authorized")
    return claims


def forward_to_router(body: bytes, request_id: str) -> tuple[int, bytes]:
    request = Request(
        AGENT_URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-Request-ID": request_id,
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=UPSTREAM_TIMEOUT_SECONDS) as response:
            return response.status, response.read(MAX_BODY_BYTES + 1)
    except HTTPError as error:
        return error.code, error.read(MAX_BODY_BYTES + 1)
    except (URLError, TimeoutError):
        raise


class GatewayHandler(BaseHTTPRequestHandler):
    server_version = "TomatoAgentGateway"
    sys_version = ""

    def send_json(self, status: int, payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Pragma", "no-cache")
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self) -> None:
        if self.path == "/healthz":
            self.send_json(200, {"status": "ok"})
        elif self.path == "/readyz":
            self.send_json(200, {"status": "ready"})
        else:
            self.send_json(404, {"error": {"type": "not_found", "message": "Not found"}})

    def do_POST(self) -> None:
        if self.path != "/api/v1/chat/completions":
            self.send_json(404, {"error": {"type": "not_found", "message": "Not found"}})
            return

        request_id = str(uuid.uuid4())
        authorization = self.headers.get("Authorization", "")
        scheme, separator, token = authorization.partition(" ")
        if not separator or scheme.lower() != "bearer" or not token:
            self.send_json(401, {"error": {"type": "authentication_error", "message": "Bearer ID token required"}})
            return

        try:
            claims = verify_admin_token(token)
        except PermissionError:
            log_event("authorization_denied", request_id=request_id)
            self.send_json(403, {"error": {"type": "authorization_error", "message": "Administrator access required"}})
            return
        except Exception:
            log_event("authentication_failed", request_id=request_id)
            self.send_json(401, {"error": {"type": "authentication_error", "message": "Invalid or expired ID token"}})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_json(400, {"error": {"type": "invalid_request_error", "message": "Invalid Content-Length"}})
            return
        if length < 1 or length > MAX_BODY_BYTES:
            self.send_json(413, {"error": {"type": "invalid_request_error", "message": "Request body must be between 1 byte and 64 KiB"}})
            return
        if self.headers.get_content_type() != "application/json":
            self.send_json(415, {"error": {"type": "invalid_request_error", "message": "Content-Type must be application/json"}})
            return

        body = self.rfile.read(length)
        try:
            payload = json.loads(body)
            if not isinstance(payload, dict):
                raise ValueError("JSON object required")
            if payload.get("model") != "tomato-troubleshooter" or payload.get("stream", False) is not False:
                raise ValueError("Unsupported model or streaming request")
            messages = payload.get("messages")
            if not isinstance(messages, list) or not messages or len(messages) > 40:
                raise ValueError("messages must contain between 1 and 40 entries")
            for message in messages:
                if not isinstance(message, dict) or message.get("role") not in {"system", "user", "assistant"}:
                    raise ValueError("Unsupported message")
                if not isinstance(message.get("content"), str) or not message["content"].strip():
                    raise ValueError("Message content must be non-empty text")
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            self.send_json(400, {"error": {"type": "invalid_request_error", "message": "Invalid chat request"}})
            return

        try:
            status, response_body = forward_to_router(body, request_id)
            if len(response_body) > MAX_BODY_BYTES:
                raise ValueError("upstream_response_too_large")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response_body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(response_body)
            log_event("request_forwarded", request_id=request_id, subject=claims.get("sub"), status=status)
        except Exception:
            log_event("upstream_unavailable", request_id=request_id)
            self.send_json(502, {"error": {"type": "upstream_error", "message": "Troubleshooting Agent unavailable", "request_id": request_id}})

    def log_message(self, format_string: str, *args: Any) -> None:
        # Never log bearer tokens, headers, bodies, or prompt text.
        log_event("http_access", path=self.path, status=args[0] if args else "unknown")


def main() -> None:
    server = ThreadingHTTPServer(("0.0.0.0", int(os.getenv("PORT", "8080"))), GatewayHandler)
    log_event("gateway_started", issuer=ISSUER, provider=FEDERATED_PROVIDER, upstream=AGENT_URL)
    server.serve_forever()


if __name__ == "__main__":
    main()
