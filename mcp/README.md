# Job service (MCP server)

Starts agent-harness runs from outside GitHub Actions: a task becomes a GitHub issue, then an ACA job execution runs the planner and the dev agent with a **pinned runner image** and opens one PR per task. A human reviews and merges.

```mermaid
flowchart LR
  U[MCP client] -->|Entra token, Jobs.Run| H[Container App agent-jobs-mcp]
  H --> S
  C[local MCP client / CLI] -->|start_job| S[mcp/server.py]
  S -->|issue as agent-harness-bot| GH[(GitHub repo)]
  S -->|ARM: jobs/start, image :vX.Y.Z| J[ACA job agent-jobs-runner]
  J -->|runner/job.py: App token| GH
  J -->|plan, dev per task| GH
```

| Tool | Input | Result |
|---|---|---|
| `start_job` | `repo` (allowlist), `task`, `harness_version?` | `job_id`, issue URL, pinned version, portal link |
| `get_status` | `job_id` | `Running` / `Succeeded` / `Failed` / `Stopped`, issue, the agent PRs (`agent/issue-N-*`) |
| `cancel` | `job_id` | stops the execution; pushed branches and PRs stay |

The service keeps no state: `job_id` is the ACA execution name, and repo and issue are read back from the execution's env.

## Security model

| Concern | How |
|---|---|
| Which repos | `AGENT_ALLOWED_REPOS` allowlist (default `LaetitiaMa1410/claude-apps-gateway-azure`), checked before any side effect. The GitHub App is also installed only on those repos. |
| GitHub writes | GitHub App `agent-harness-bot` (contents, issues, pull requests read/write; metadata read; no webhook). Every step gets a fresh installation token scoped to the one repo (1 h). PRs are authored by the bot, so the repo's `pull_request` workflows run. |
| Copilot | Fine-grained PAT with only **Copilot Requests** (`COPILOT_GITHUB_TOKEN`); the Copilot CLI can't use App tokens. The agents never see the App key or the installation token (`--secret-env-vars`). |
| Who asked | `requested_by` (default `AGENT_REQUESTED_BY` = `LaetitiaMa1410`) must have write access; `run_agent.py` checks it. The tools don't take it from the client. The hosted server writes the Entra caller (`preferred_username`) into the issue ("signed in as …") and logs `AUDIT caller=… action=job.start|job.cancel`. |
| Who may call (hosted) | Entra v2 access token for `api://<client>/Jobs.Run`, checked by `entra_auth.py`: signature (tenant JWKS), issuer, audience, expiry, tenant, scope `Jobs.Run` and app role `Jobs.Operator`. The service principal requires assignment, so users without the role get no token at all. |
| Secrets | ACA job secrets `github-app-id`, `github-app-private-key`, `copilot-github-token`, set over ARM by `setup_secrets.py`. Terraform only creates placeholders (`unset`) and ignores later changes. No Key Vault: tenants that force `publicNetworkAccess=Disabled` on vaults would need private networking for the job and the server. |
| Azure access | `DefaultAzureCredential` (locally `az login`, hosted: user-assigned identity `agent-jobs-mcp-uami` via `AZURE_CLIENT_ID`) with **Container Apps Jobs Operator** on the job (start, stop, read secrets). |
| Version | Image tag `AGENT_HARNESS_VERSION` (default `v1.1.0`), override per call with `harness_version` (`vX.Y.Z`, `vX`, `vX.Y.Z-rc.N`). |

## Setup (once)

1. **Infra:** `infra/terraform/agent-jobs` (see [infra/terraform/README.md](../infra/terraform/README.md)). Output `mcp_settings` holds `AGENT_JOB_ID` and `AGENT_RUNNER_REPO`.
2. **Python:** `python3 -m venv .venv && .venv/bin/pip install -r mcp/requirements.txt`
3. **Credentials:** `AGENT_JOB_ID=<id> .venv/bin/python mcp/setup_secrets.py`, open http://localhost:8765:
   1. *Create GitHub App on GitHub* → GitHub creates the App from the manifest and redirects back; App id and key go into the job secrets.
   2. Install the App: *Only select repositories* → the allowed repos.
   3. Create a [fine-grained PAT](https://github.com/settings/personal-access-tokens/new) with only the account permission *Copilot Requests* and paste it.

   Rotate the PAT the same way (step 3). A new App key: generate it on the App's settings page and run step 1 again with a new App, or set the secret with `az containerapp job secret set`.

## Use

```bash
export AGENT_JOB_ID=/subscriptions/.../providers/Microsoft.App/jobs/agent-jobs-runner
export AGENT_RUNNER_REPO=<acr>.azurecr.io/agent-harness-runner

# CLI (same code as the tools)
.venv/bin/python mcp/agent_jobs.py start --repo LaetitiaMa1410/claude-apps-gateway-azure --task "Fix the typo in docs/x.md"
.venv/bin/python mcp/agent_jobs.py status <job_id>
.venv/bin/python mcp/agent_jobs.py cancel <job_id>

# MCP server (stdio), e.g. in ~/.copilot/mcp-config.json or a client's MCP settings
.venv/bin/python mcp/server.py
```

```json
{ "mcpServers": { "agent-harness-jobs": {
  "type": "local", "command": "/path/to/.venv/bin/python", "args": ["/path/to/agent-harness/mcp/server.py"],
  "env": { "AGENT_JOB_ID": "...", "AGENT_RUNNER_REPO": "..." }, "tools": ["*"] } } }
```

`--http` serves streamable HTTP on `127.0.0.1:8000` without auth (local only; the server refuses another host without Entra settings).

## Hosted (ACA, Entra sign-in)

Terraform module `agent-jobs-mcp` (root `infra/terraform/agent-jobs`) runs the image `<acr>/agent-harness-mcp:vX.Y.Z` (built by `release.yml`) as Container App `agent-jobs-mcp` in the job's environment: external ingress, scale 0–2, no secrets.

| Piece | Value |
|---|---|
| Endpoint | `terraform output mcp_url` → `https://agent-jobs-mcp.<env domain>/mcp` (streamable HTTP, stateless) |
| Health | `GET /healthz` (no auth) |
| OAuth metadata (RFC 9728) | `GET /.well-known/oauth-protected-resource/mcp` → Entra issuer, scope. A `401` carries `WWW-Authenticate: Bearer resource_metadata=…`, so MCP clients find Entra themselves. |
| App registration | `agent-jobs-mcp (agent-harness job service)`: identifier URI `api://<client>`, delegated scope `Jobs.Run`, app role `Jobs.Operator` (assigned to `mcp_user_object_ids`, default `operator_object_ids`), v2 tokens, single tenant. `terraform output mcp_entra`. |
| Pre-authorized clients | Azure CLI (`04b07795-…`) for tests, no consent prompt |
| Server settings | `ENTRA_TENANT_ID`, `ENTRA_CLIENT_ID`, `MCP_PUBLIC_URL`, plus the `AGENT_*` settings above |

Token validation happens in the app, not in Easy Auth: Easy Auth would also block the metadata endpoint that OAuth clients need.

Test from a shell (user with the app role, `az login` in the tenant):

```bash
export MCP_URL=$(terraform -chdir=infra/terraform/agent-jobs output -raw mcp_url)
export MCP_SCOPE=$(terraform -chdir=infra/terraform/agent-jobs output -json mcp_entra | jq -r .scope)
.venv/bin/python mcp/remote.py tools                      # token via az account get-access-token
.venv/bin/python mcp/remote.py start --repo LaetitiaMa1410/claude-apps-gateway-azure --task "..."
.venv/bin/python mcp/remote.py status <job_id>
```

Other MCP clients send the same token as a bearer header:

```json
{ "mcpServers": { "agent-harness-jobs": {
  "type": "http", "url": "https://agent-jobs-mcp.<env domain>/mcp",
  "headers": { "Authorization": "Bearer <token from az account get-access-token --scope api://<client>/Jobs.Run>" }, "tools": ["*"] } } }
```

### Connectors with OAuth (Cowork, M365 Copilot)

The app registration is also an OAuth client; nothing else changes on the server.

| Step | Detail |
|---|---|
| Redirect URIs | Already set (`oauth_redirect_uris`): `https://claude.ai/api/mcp/auth_callback`, `https://claude.com/api/mcp/auth_callback`, `https://teams.microsoft.com/api/platform/v1.0/oAuthRedirect`. Add others via the variable. |
| Client secret | Create manually on the app registration (*Certificates & secrets*), store it only in the connector. Not in Terraform state. |
| Connector settings | Authorization URL `https://login.microsoftonline.com/<tenant>/oauth2/v2.0/authorize`, token URL `…/oauth2/v2.0/token`, client id = `mcp_entra.client_id`, scope `api://<client>/Jobs.Run offline_access`. |
| Consent | Users with the app role consent to `Jobs.Run` once (tenant policy permitting); an admin can grant tenant-wide consent instead. |
| Who | Only users with the role `Jobs.Operator`; the repo allowlist still applies. |

Microsoft 365 Copilot Cowork plugin (skill + this connector): [cowork/README.md](../cowork/README.md).

### Other tenants (`ENTRA_EXTRA_APPS`)

A user from another Entra tenant (for example a demo tenant with Cowork) signs in with an app registration **in their own tenant**. The server trusts it in addition to its own app; it is no multi-tenant app and there is no API key.

| Piece | Detail |
|---|---|
| App in the other tenant | Root `infra/terraform/agent-jobs-tenant` (module `agent-jobs-mcp-tenant-app`): same scope `Jobs.Run`, app role `Jobs.Operator` (assigned to `user_object_ids`), v2 tokens, redirect URIs, Azure CLI pre-authorized. Output `tenant_app.extra_entra_app`. |
| Server setting | `ENTRA_EXTRA_APPS="<tenant>:<client> …"` (space or comma separated). Terraform: `extra_entra_apps` in the root `agent-jobs`. |
| Check per token | The unverified `tid` + `aud` select one trusted app; then signature (that tenant's keys), issuer, audience, tenant, scope and role are checked against **that** app. Any mismatch → `401`. |
| Metadata | `/.well-known/oauth-protected-resource` still names only the server's own tenant. Clients of other tenants are configured with explicit URLs: `https://login.microsoftonline.com/<other tenant>/oauth2/v2.0/authorize` and `…/token`, scope `api://<other client>/Jobs.Run offline_access`. |
| Audit | The log line and the issue carry the caller's `preferred_username`; the tenant id is in the claims. |

Test with a token from the other tenant (separate az profile, so the default login stays):

```bash
AZURE_CONFIG_DIR=~/.azure-<tenant> az login --tenant <tenant> --allow-no-subscriptions --use-device-code
MCP_TOKEN=$(AZURE_CONFIG_DIR=~/.azure-<tenant> az account get-access-token --scope api://<other client>/Jobs.Run --query accessToken -o tsv) \
  .venv/bin/python mcp/remote.py tools
```

## Files

| File | What |
|---|---|
| `agent_jobs.py` | Core logic + CLI: validation, ARM calls, GitHub calls as the App |
| `server.py` | MCP tools (SDK `mcp` 2.x, `MCPServer`); stdio, local HTTP or hosted with Entra |
| `remote.py` | Shell client for the hosted server (token via `az`) |
| `entra_auth.py` | Entra access token validation (`TokenVerifier`) for the hosted server, incl. trusted apps of other tenants |
| `Dockerfile` | Image `agent-harness-mcp` (built with `az acr build`) |
| `setup_secrets.py` | Local setup page: App manifest flow and PAT → job secrets |
| `../runner/job.py` | Job entrypoint: clone as the App, `run_agent.py plan`, then `dev` per task |
| `../runner/github_app.py` | App JWT → installation token (shared by job and server) |

Tests: `python3 -m pytest -q mcp runner` (no network, no Azure; tokens are signed with a test key).
