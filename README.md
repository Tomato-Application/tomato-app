# Tomato application services

This repository owns Tomato application source, tests, and container build contexts. Platform infrastructure and Kubernetes deployment configuration live in `tomato-infrastructure` and `tomato-argocd`, respectively.

## Services

- `services/agent-ui`: administrator-facing troubleshooting console. It is a static web application and does not contain Kubernetes or AWS credentials.

See each service README for its API contract, local development, container build, and security boundaries.
