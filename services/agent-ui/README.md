# Tomato Agent UI

A lightweight, static administrator console for the Tomato troubleshooting agent. It is intentionally separate from the Agent Router and contains no AWS credentials, Kubernetes credentials, model keys, or tool credentials.

## API contract

The UI sends chat requests to the same-origin path `POST /api/v1/chat/completions` using an OpenAI-compatible request:

```json
{
  "model": "tomato-troubleshooter",
  "messages": [
    {"role": "user", "content": "Show unhealthy pods in the dev cluster"}
  ],
  "stream": false
}
```

It expects `choices[0].message.content` in the response. The future Agent Gateway must own authentication, authorization, request limits, model/tool policy, and forwarding to the Strands agent. The UI never calls the Agent Router or Kubernetes API directly.

The endpoint is not live until the Agent Gateway is implemented and its HTTPRoute is connected. The UI reports backend connection failures instead of simulating agent responses.

## Local development

Open `index.html` in a browser or run a local static server:

```bash
python -m http.server 8080
```

The page is served on `http://localhost:8080`. Chat requests require a compatible local gateway at `/api/v1/chat/completions`.

## Container build

```bash
docker build -t tomato-agent-ui:dev services/agent-ui
docker run --rm -p 8080:8080 tomato-agent-ui:dev
```

Health check: `GET /healthz`.

## Security and deployment

- Runs as a non-root user on port 8080.
- Read-only static content; no runtime secrets or writable application state.
- Security headers and a restrictive Content Security Policy are configured in Nginx.
- The UI does not embed credentials or call model APIs directly.
- Publish the image through the approved in-VPC self-hosted build runner and pin its immutable ECR digest in `tomato-argocd`.
- Do not expose the UI with a public route until the Agent Gateway authentication boundary is active.
