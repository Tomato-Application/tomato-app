# Tomato Troubleshooting Agent

Authenticated orchestration tier between Agent Gateway, Diagnostic MCP and Agent Router. The agent invokes read-only MCP tools for supported live Kubernetes questions. Non-cluster general questions are forwarded to the Router with an explicit instruction not to invent live cluster state.

## Current live diagnostics

- Cluster node total and Ready/not-Ready counts.
- Namespace pod totals and phase breakdown.
- Namespace pod listing (maximum 100 entries).
- Recent pod logs (up to 2,000 lines and 64 KiB; optional container selection).

Unsupported cluster-specific questions fail closed with an explanation instead of falling through to model-generated guesses. Pod-log intent matching accepts common natural-language variants and extracts pod and namespace names rather than relying on fixed resource names.

Upstream diagnostic failures return a request ID and failing service stage; structured server logs include the request ID and exception class without logging prompts, credentials or diagnostic payloads. The image workflow runs the troubleshooting-agent unit tests before building images.

## Security boundary

- No Kubernetes service-account token, Kubernetes RBAC or AWS IAM permissions.
- Calls only the internal Diagnostic MCP service for live cluster state and the internal Agent Router for general language responses.
- Never logs prompts, tokens or diagnostic payloads.
- Diagnostic MCP owns the projected read-only Kubernetes identity.
