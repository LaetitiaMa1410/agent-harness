# Job service (MCP server)

Starts agent-harness runs from outside GitHub Actions: a task becomes a GitHub issue, then an ACA job execution runs the planner and the dev agent with a **pinned runner image** and opens one PR per task. A human reviews and merges.

```mermaid
flowchart LR
  C[MCP client / CLI] -->|start_job| S[mcp/server.py]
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
| Who asked | `requested_by` (default `AGENT_REQUESTED_BY` = `LaetitiaMa1410`) must have write access; `run_agent.py` checks it. Locally this is trusted input; a hosted server must take it from the caller's identity. |
| Secrets | ACA job secrets `github-app-id`, `github-app-private-key`, `copilot-github-token`, set over ARM by `setup_secrets.py`. Terraform only creates placeholders (`unset`) and ignores later changes. No Key Vault: tenants that force `publicNetworkAccess=Disabled` on vaults would need private networking for the job and the server. |
| Azure access | `DefaultAzureCredential` (locally `az login`) with **Container Apps Jobs Operator** on the job (start, stop, read secrets). |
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

`--http` serves streamable HTTP on `127.0.0.1:8000` for a later hosted deployment (ACA with Entra auth; not part of this version).

## Files

| File | What |
|---|---|
| `agent_jobs.py` | Core logic + CLI: validation, ARM calls, GitHub calls as the App |
| `server.py` | MCP tools (SDK `mcp` 2.x, `MCPServer`) |
| `setup_secrets.py` | Local setup page: App manifest flow and PAT → job secrets |
| `../runner/job.py` | Job entrypoint: clone as the App, `run_agent.py plan`, then `dev` per task |
| `../runner/github_app.py` | App JWT → installation token (shared by job and server) |

Tests: `python3 -m pytest -q mcp runner` (no network, no Azure).
