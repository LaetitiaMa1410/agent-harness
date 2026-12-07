# Changelog

## v1.3.0

Microsoft 365 Copilot Cowork and other tenants.

- `mcp/entra_auth.py`: trusts app registrations of other tenants in addition (`ENTRA_EXTRA_APPS="<tenant>:<client> …"`). The token's `tid` + `aud` select the app; keys, issuer, audience, scope and role are checked against it. No multi-tenant app, no API key.
- `mcp/server.py`: tool annotations (`get_status` read-only, `cancel` destructive), so clients such as Cowork ask before `start_job` and `cancel`.
- `cowork/`: Cowork plugin package (manifest 1.29, skill `feature-request-handoff`, connector `agent-harness-jobs` with `OAuthPluginVault`), `build.py` builds the ZIP.
- Terraform: module `agent-jobs-mcp-tenant-app` and root `agent-jobs-tenant` (app registration in another tenant); `extra_entra_apps` in `agent-jobs-mcp` and the root `agent-jobs`. CI validates the new root and runs the `cowork` tests.

## v1.2.0

Hosted job service: the MCP server runs on ACA with Entra sign-in.

- `mcp/server.py`: hosted mode (`ENTRA_TENANT_ID`, `ENTRA_CLIENT_ID`, `MCP_PUBLIC_URL`) with OAuth protected-resource metadata (RFC 9728), `/healthz`, host/origin checks, stateless streamable HTTP. Audit log per call; the Entra caller is recorded in the issue.
- `mcp/entra_auth.py`: Entra v2 access token validation (signature, issuer, audience, tenant, scope `Jobs.Run`, app role `Jobs.Operator`).
- Image `<SANDBOX_ACR>/agent-harness-mcp:vX.Y.Z` (+ `:vX`), built by `release.yml` with `az acr build`; CI checks the build.
- Terraform module `agent-jobs-mcp` (app registration prepared for OAuth connectors, identity, Container App) wired into the root `agent-jobs`. Module `agent-jobs`: new outputs, `workload_profile_name` declared (no change in Azure).

## v1.1.0

Job service: start agent runs from outside GitHub Actions.

- `mcp/`: MCP server (`start_job`, `get_status`, `cancel`) and CLI. A task becomes a GitHub issue, then an ACA job execution runs with the pinned runner image. Repo allowlist; stateless (`job_id` = execution name). Setup page `setup_secrets.py` creates the GitHub App from a manifest and stores the credentials as job secrets.
- `runner/job.py`: job entrypoint (clone, `plan`, then `dev` per task). `runner/github_app.py`: GitHub App installation tokens (one repo, fresh per step) instead of a PAT for clone, push, issues and PRs.
- Runner image: GitHub CLI (checksum-verified), PyJWT and cryptography. `run_agent.py` uses `AGENT_RUN_URL` as the run link outside Actions.
- Terraform module `agent-jobs` (ACA environment + manual job, identity with AcrPull, job secrets as placeholders, Container Apps Jobs Operator for operators) and the root `infra/terraform/agent-jobs`.
- CI runs the `mcp` tests and validates the `agent-jobs` root.

## v1.0.0

First release as its own repo. Layer (a) of the harness from `LaetitiaMa1410/claude-apps-gateway-azure` at commit `41d576d9685f19bc9dc98fe7e259b0d6ca8eee4e` (`harness-v1.0`+), made generic:

- Copilot CLI plugin `agent-harness`: agents `planner`, `dev`, `tester`, `reviewer`, `security`, `harness-optimizer`; skills `write-spec`, `eval-case`, `plan-feature`, `review-pr`, `improve-harness` (the former prompts).
- `reviewer` and `security` keep a generic core and load the repo skills `review-checklist` and `security-focus`.
- Runner separates the harness root from the consumer repo; limits and paths come from `.github/agent-harness.yml`. Agents are called as `agent-harness:<role>`.
- `evals/replay.py`: `--repo` (repeatable) for replaying consumer cases from the harness repo; `--baseline` scores the base ref's cases with the current checker.
- `evals/lint_harness.py`: plugin layout and consumer layout (flags local agents that shadow the plugin).
- Runner image `<SANDBOX_ACR>/agent-harness-runner:vX.Y.Z` (+ `:v1`) with CLI and plugin preinstalled, built in ACR with `az acr build` (no local Docker).
- Reusable workflows `agent-run`, `agent-review`, `agent-image`; `harness-optimize` for this repo; `release`.
- Terraform modules `agent-sandbox` (with `extra_github_subjects`) and `agent-observability`.
