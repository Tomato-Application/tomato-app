# Tomato Agent Router

Internal model-routing service for the Tomato agent platform. It exposes an OpenAI-compatible chat-completions contract to trusted in-cluster callers and invokes only the two approved Bedrock models through the EKS Pod Identity role.

## Model policy

- Model: US Anthropic Claude Haiku 4.5 inference profile `us.anthropic.claude-haiku-4-5-20251001-v1:0`
- Bedrock region: `us-west-2`

The inference profile ID and region are constants in the service, not request-controlled values. The router uses the AWS SDK default credential chain and the dedicated `tomato-agent-router` ServiceAccount's EKS Pod Identity association. Do not add static AWS credentials or mount Kubernetes API tokens.

The router invokes one approved model profile. It does not silently switch providers or models on throttling; transient Bedrock failures are surfaced as upstream errors so operators can distinguish capacity/quota problems from application errors. The AWS SDK applies a bounded standard retry policy.

## Langfuse tracing

When `LANGFUSE_PROJECT_ID` and `LANGFUSE_SECRET_KEY` are set, the router exports OpenTelemetry traces to Langfuse using the OTLP/HTTP endpoint. `LANGFUSE_OTEL_ENDPOINT` is optional and defaults to `http://langfuse-web.langfuse.svc.cluster.local:3000/api/public/otel/v1/traces`. The exporter uses Langfuse ingestion version 4 headers. `DEPLOYMENT_ENVIRONMENT` defaults to `dev` and is attached as a resource attribute.

Spans cover the router chat request and Bedrock inference. They contain request correlation IDs, selected model IDs/route, token counts, HTTP status, and error type. Prompt text, model output, authorization headers, credentials, and Kubernetes resource contents are never attached to spans. If Langfuse credentials are absent, tracing is disabled and the router continues to serve requests; deployment should provide both values from the existing AWS Secrets Manager secret through External Secrets Operator.

## API

- `GET /healthz`: process health.
- `GET /readyz`: configuration readiness (does not invoke Bedrock).
- `POST /v1/chat/completions`: non-streaming OpenAI-compatible chat request.

Request:

```json
{
  "model": "tomato-troubleshooter",
  "messages": [
    {"role": "system", "content": "You are a concise infrastructure assistant."},
    {"role": "user", "content": "Explain why this deployment is unavailable."}
  ],
  "max_tokens": 1024,
  "stream": false
}
```

Response follows the OpenAI chat-completion shape. The returned `model` remains the stable alias `tomato-troubleshooter`; logs record whether primary or fallback routing was used, never the prompt text.

Only text messages with `system`, `user`, and `assistant` roles are accepted. Tool calls, image input, streaming and caller-selected model IDs are deliberately unsupported in this first slice.

## Security

- Internal ClusterIP service only; no Ingress, Gateway route or public listener.
- The caller-facing Agent Gateway must authenticate administrators and enforce request/tool policy.
- NetworkPolicy must restrict ingress to the Agent Gateway and egress to required AWS Bedrock endpoints.
- The router has no Kubernetes RBAC and must use `automountServiceAccountToken: false`.
- Pod Identity is the only AWS credential source. IAM is limited to `bedrock:InvokeModel` for the approved US Claude Haiku 4.5 inference profile and its destination foundation-model ARNs in `us-east-1`, `us-east-2` and `us-west-2`.
- Request bodies and prompt text are never written to logs. Logs contain request IDs, selected model aliases and error codes only.
- Request bodies are limited to 64 KiB and max output tokens are capped at 4096.

## Local development

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python -m router.server
```

Health check: `http://localhost:8080/healthz`. Model calls require AWS credentials with `bedrock:InvokeModel` permission on the US Claude Haiku 4.5 inference profile and its destination foundation-model ARNs in `us-east-1`, `us-east-2` and `us-west-2`.

Run tests:

```bash
python -m unittest discover -s tests -v
```

## Container

```bash
docker build -t tomato-agent-router:dev services/agent-router
docker run --rm -p 8080:8080 tomato-agent-router:dev
```

The image must be built by the approved in-VPC self-hosted build path and deployed by digest from `tomato-argocd`. This source PR does not create a workload with a placeholder image.

## Operations

The first deployment must run under the existing `tomato-agent-router` ServiceAccount. Verify the Pod Identity caller ARN from inside the router pod before enabling traffic. Verify both model invocation paths separately; successful STS identity validation alone does not prove Bedrock model access or quota.
