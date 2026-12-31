# Tomato Agent Gateway

The authenticated, in-cluster entry point for the Agent UI. The Gateway validates Cognito ID tokens issued after IAM Identity Center SAML federation, authorizes the designated federated administrator group, validates the chat request envelope, and forwards approved requests to the internal Troubleshooting Agent.

## Identity and authorization

- Cognito User Pool issuer: `https://cognito-idp.us-east-1.amazonaws.com/us-east-1_NYqK3xkbc`
- Public SPA app client: `70i98b1livtbqacffbfodvf4ml` (no client secret; Authorization Code + PKCE)
- SAML provider: `TomatoIdentityCenter`
- Cognito federated provider group: `us-east-1_NYqK3xkbc_TomatoIdentityCenter`

The IAM Identity Center SAML application is assigned exclusively to the administrator group. Cognito only permits users assigned to that SAML application to federate. The Gateway independently verifies the JWT signature against the User Pool JWKS, RS256 algorithm, issuer, audience, expiry, token use, federated SAML provider identity, and exact Cognito federated-provider group. The group claim is Cognito's provider-generated group, not a direct copy of the IAM Identity Center group name; its authorization meaning depends on maintaining the exclusive application assignment above.

Use the Cognito **ID token** as the bearer token. Access tokens are rejected because this API validates the ID-token audience and `token_use=id`. Never log or persist tokens in Gateway logs. No client secret is used or required.

## API

- `GET /healthz`: process health.
- `GET /readyz`: process readiness.
- `POST /api/v1/chat/completions`: authenticated OpenAI-compatible non-streaming request. The Gateway forwards to `http://tomato-troubleshooting-agent.agent.svc.cluster.local:8080/v1/chat/completions`.

The Gateway accepts only the `tomato-troubleshooter` model alias, text messages with system/user/assistant roles, and non-streaming requests. The Troubleshooting Agent, Diagnostic MCP and Router remain internal and have no public API routes of their own. The Gateway has no Kubernetes or AWS permissions.

## Runtime configuration

| Variable | Default |
| --- | --- |
| `COGNITO_ISSUER` | Tomato dev User Pool issuer above |
| `COGNITO_CLIENT_ID` | Public SPA client ID above |
| `COGNITO_IDENTITY_PROVIDER` | `TomatoIdentityCenter` |
| `COGNITO_FEDERATED_GROUP` | Cognito provider-generated group above |
| `TROUBLESHOOTING_AGENT_URL` | Internal Troubleshooting Agent service URL |
| `PORT` | `8080` |

## Network and deployment boundary

- ClusterIP only. Do not expose this service directly through a public LoadBalancer or Ingress.
- Only the Agent UI workload may reach the Gateway. The Gateway may reach the Router. The Router may not be reachable directly from the UI or external clients.
- Apply default-deny ingress/egress NetworkPolicies after verifying the EKS network policy dataplane is enabled.
- The Gateway has no AWS permissions and no Kubernetes API permissions.
- The Router continues to use its dedicated Pod Identity role for Bedrock only.
- The Agent UI must obtain an ID token using Authorization Code + PKCE and send it as a bearer token. Do not put tokens in URLs or logs.

## Validation

Run unit tests with `python -m unittest discover -s tests -v`. Build with Docker Engine on the approved in-VPC self-hosted runner. Before routing production traffic, validate the full browser sign-in, token signature/claim checks, denied unauthenticated requests, and successful authorized request through the Gateway. Confirm the Cognito app callback URL includes the deployed Agent UI origin and callback path.
