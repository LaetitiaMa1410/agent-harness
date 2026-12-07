# Agent harness

The agent harness is everything an agent reads before and while it works: roles, skills, guards and evals. This repo is **layer (a)**, the generic team harness. It is versioned with SemVer and consumed by repos at a pinned version.

## Three layers

```mermaid
flowchart TB
  A["(a) Team harness – this repo, vX.Y.Z<br/>agents · process skills · runner · eval scripts · workflows"]
  B["(b) Repo knowledge – consumer repo<br/>AGENTS.md · path instructions · domain skills · review-checklist · security-focus"]
  C["(c) Feature – consumer repo<br/>issue / spec · eval case · golden diff"]
  A --> B --> C
```

| Layer | Lives in | Changes when |
|---|---|---|
| **(a) Team harness** | this repo | The team changes how it works (roles, review bar, process, guards) |
| **(b) Repo knowledge** | consumer repo | Architecture, commands or conventions of that repo change |
| **(c) Feature** | consumer repo | A feature is requested |

Rule of thumb: a sentence that names a consumer's files, roles or domain belongs in (b). A sentence about one feature belongs in (c).

## What a release contains

One version `vX.Y.Z` covers three artifacts built from the same commit:

| Artifact | Consumed as |
|---|---|
| **Copilot CLI plugin** `agent-harness` (`plugin.json`: `agents/`, `skills/`) | `copilot plugin marketplace add LaetitiaMa1410/agent-harness#v1.0.0` then `copilot plugin install agent-harness@agent-harness`. Agents are called `agent-harness:<role>` |
| **Runner image** `<SANDBOX_ACR>/agent-harness-runner:vX.Y.Z` (and `:vX`), built with `az acr build` | ACA Sandbox base image, or standalone (e.g. an ACA job) with `python3 /opt/agent-harness/runner/run_agent.py …`, outside GitHub Actions too |
| **Reusable workflows** `agent-run.yml`, `agent-review.yml`, `agent-image.yml` | `uses: LaetitiaMa1410/agent-harness/.github/workflows/agent-run.yml@v1.0.0` |

The reusable workflows check out the harness at the caller's pinned ref (`job.workflow_sha`) into `.agent-harness/` and install the plugin from there, so runner, agents and skills always have the same version. Traces record it as `harness.version`.

## File map

| Path | Purpose |
|---|---|
| `plugin.json`, `.github/plugin/marketplace.json` | Plugin manifest and marketplace entry (versions must match the release) |
| `agents/planner.agent.md` | Spec and tasks only, no code |
| `agents/dev.agent.md` | One task, with tests |
| `agents/tester.agent.md` | Tests only, no product code |
| `agents/reviewer.agent.md` | Core review checklist; loads the repo skill `review-checklist` |
| `agents/security.agent.md` | Generic security review; loads the repo skill `security-focus` |
| `agents/harness-optimizer.agent.md` | Harness PR from eval insights; harness files only |
| `skills/write-spec/`, `skills/eval-case/` | Issue → spec; how to write an eval case |
| `skills/plan-feature/`, `skills/review-pr/`, `skills/improve-harness/` | Entry points used by the runner (were prompts; plugins can't ship prompts) |
| `templates/feature-spec.md` | Agent-ready issue/spec format (copy into `.github/ISSUE_TEMPLATE/`) |
| `templates/agent-harness.yml` | Example consumer config |
| `runner/run_agent.py` | Control plane: plan / dev / review / optimize, guards, backends |
| `runner/aca_sandbox.py` | Backend `aca-sandbox`: one ACA Sandbox per agent call |
| `runner/telemetry.py`, `runner/foundry.py` | OTel spans → App Insights; Foundry External Agents, insights, issue |
| `runner/Dockerfile` | Runner image (CLI + plugin + runner + gh) |
| `runner/job.py`, `runner/github_app.py` | ACA job entrypoint for the job service; GitHub App installation tokens |
| `mcp/agent_jobs.py`, `mcp/server.py`, `mcp/setup_secrets.py`, `mcp/entra_auth.py`, `mcp/Dockerfile` | Job service: core + CLI, MCP tools, one-time credential setup, Entra token check (own tenant + trusted apps of other tenants) and image of the hosted server ([README](mcp/README.md)) |
| `cowork/` | Microsoft 365 Copilot Cowork plugin: skill `feature-request-handoff` + connector to the hosted MCP server, `build.py` packs the ZIP ([README](cowork/README.md)) |
| `evals/check.py`, `evals/replay.py`, `evals/lint_harness.py` | Eval checker, replay gate, harness lint |
| `.github/actions/agent-setup/` | Runner setup per backend; installs the plugin from the pinned checkout |
| `.github/workflows/agent-run.yml`, `agent-review.yml`, `agent-image.yml` | Reusable workflows (`workflow_call`) |
| `.github/workflows/harness-optimize.yml` | Optimizer loop for this repo |
| `.github/workflows/release.yml`, `ci.yml` | Release of all three artifacts; tests, lint, Terraform and image build (`az acr build --no-push`, only with Azure configured) |
| `infra/terraform/modules/agent-sandbox`, `agent-observability`, `agent-jobs`, `agent-jobs-mcp`, `agent-jobs-mcp-tenant-app`; roots `infra/terraform/agent-jobs`, `infra/terraform/agent-jobs-tenant` | Optional Azure modules ([README](infra/terraform/README.md)) |

## Consuming the harness

A consumer repo keeps layers (b) and (c) and pins (a):

| Consumer file | What |
|---|---|
| `AGENTS.md` | Architecture, commands, conventions. Agents read it first |
| `.github/skills/review-checklist/`, `.github/skills/security-focus/` | Repo-specific review and security focus, loaded by `reviewer` and `security` |
| `.github/skills/<domain>/`, `.github/instructions/` | Domain knowledge |
| `.github/agent-harness.yml` | Limits and paths: `max_tasks`, `max_files`, `opt_max_files`, `protected`, `harness_files`, `security_paths` ([template](templates/agent-harness.yml)) |
| `evals/cases/`, `evals/golden/` | Eval cases and merged reference diffs |
| `.github/workflows/agent-run.yml`, `agent-review.yml` | Thin callers with `uses: …@vX.Y.Z` and `secrets: inherit` (examples in the header of each reusable workflow) |
| `.github/workflows/ci.yml` | Tests (b) and `python3 .agent-harness/evals/check.py` (a) on agent PRs. Must keep this file name: the runner dispatches `ci.yml` and `agent-review.yml` by name |

Do **not** keep local copies of the runner agents in `.github/agents/`: they would shadow the plugin. `evals/lint_harness.py` (consumer layout) flags that.

Updating = bump the ref in the callers (and `SANDBOX_IMAGE` via `agent-image`) in one PR. CI and the replay gate show whether the new version still delivers.

## Agent run (headless, GitHub Actions)

```mermaid
flowchart LR
  L["Issue + label agent:run<br/>(write access only)"] --> P["agent-run · plan<br/>agent-harness:planner → docs/specs/…<br/>branch agent/issue-N-spec"]
  P -->|"tasks T1…Tn (max_tasks)"| D["agent-run · dev (sequential)<br/>agent-harness:dev → agent/issue-N-tK<br/>stacked PR 'Refs #N' + Eval-Case"]
  D --> R["agent-review<br/>reviewer (+ security)<br/>PR comment, never approves"]
  D --> C["consumer ci.yml<br/>tests + evals/check.py"]
  R --> H[Human merges]
  C --> H
```

- **Control plane vs. backend.** The workflows only provide a runner, tokens and permissions. `runner/run_agent.py` reads the issue or PR, creates branches, starts one Copilot CLI agent per step, checks the guards, commits, pushes and opens PRs. Agent execution sits behind `Backend.run(AgentRequest)`: `local` (Copilot CLI on the runner) or `aca-sandbox`. Repo variable `AGENT_BACKEND` or workflow input `backend` selects it.
- **CLI call:** `copilot -p <prompt> --agent agent-harness:<role> --no-ask-user --silent --disable-builtin-mcps --secret-env-vars … --allow-tool … --deny-tool …`. In `-p` mode every tool request without an allow rule is denied; deny rules always win.
  - **planner:** writes `docs/specs/**` only.
  - **dev:** write plus `python3`, `git add/commit/diff`, `terraform fmt`. Protected paths are checked after the run.
  - **reviewer/security:** no writes.
  - Always denied: `git push`, `gh`, `curl`, `wget`, `az`, `terraform apply/destroy`, `env`, `printenv`. No agent gets a token in its shell.
- **Guards.** Only writers can trigger a run (the runner checks the sender's permission and removes the label). One run per issue. `max_tasks`, `max_files`, optional `AGENT_MAX_AI_CREDITS`, timeouts per agent and job. The planner may change only one spec file; dev may not touch `protected` paths. Issue and PR text is passed as marked untrusted data.
- **Auth.** The CLI uses `COPILOT_GITHUB_TOKEN` if set, else `GITHUB_TOKEN` with `copilot-requests: write` (needs the org policy "Allow use of Copilot CLI billed to the organization").
- **Follow-up workflows.** PRs opened with `GITHUB_TOKEN` don't trigger `pull_request` workflows. With the secret `AGENT_PR_TOKEN` they do; without it the runner dispatches `ci.yml` and `agent-review.yml`.
- **Stacked tasks.** T1 targets `main`; Tk targets T(k-1). Merge in order with "Automatically delete head branches" on.
- **Merging.** No auto-merge. A human merges.

### Consumer setup (once)

| What | How |
|---|---|
| Label | `gh label create agent:run --color 5319e7` |
| `COPILOT_GITHUB_TOKEN` (secret) | Fine-grained PAT with **Copilot Requests**. Not needed with the org policy |
| `AGENT_PR_TOKEN` (secret, optional) | Fine-grained PAT for the repo: Contents, Pull requests, Issues read/write |
| Actions settings | "Allow GitHub Actions to create and approve pull requests" on |
| Delete head branches | `gh api -X PATCH repos/OWNER/REPO -F delete_branch_on_merge=true` |
| Branch protection | `main`: require PR, `ci` checks, 1 human approval |

## Backend `aca-sandbox`

- **Only the execution moves.** `runner/aca_sandbox.py` runs the same `copilot -p …` command in a fresh ACA Sandbox per agent call. The image is the runner image plus the consumer's test dependencies (`agent-image.yml`), because sandbox egress is default-deny.
- **Round trip.** The checkout goes in as a git bundle; commits come back as a bundle, uncommitted changes as a patch. All guards run unchanged.
- **No token in the sandbox.** `COPILOT_GITHUB_TOKEN` is a sandbox-group secret; the egress proxy sets the `Authorization` header for `api.github.com` and `*.githubcopilot.com` only.
- **Setup:** Terraform module `agent-sandbox`, then repo variables from `github_variables` (`AZURE_*`, `SANDBOX_*`), `SANDBOX_IMAGE` from `agent-image`, `AGENT_BACKEND=aca-sandbox`. Jobs run in the environment `agent-sandbox` (OIDC subject = the caller repo). `agent-image` builds on `<SANDBOX_ACR>/agent-harness-runner:<version>`; a consumer with another ACR runs `az acr import` first or passes `base-image`.
- **Check:** `python3 runner/aca_sandbox.py probe`.

## Job service (MCP)

Starts runs without GitHub Actions, e.g. from an MCP client. `start_job(repo, task, harness_version?)` creates an issue and starts an execution of the ACA job `agent-jobs-runner` with the image `agent-harness-runner:<harness_version>` (default: this release). `runner/job.py` clones the repo with a GitHub App installation token, runs `run_agent.py plan`, then `dev` per task, and the PRs come from the App `agent-harness-bot`. Only allowlisted repos; the App is installed only there. `get_status` and `cancel` take the execution name. Setup and security model: [mcp/README.md](mcp/README.md). Hosted: Container App `agent-jobs-mcp` (image `agent-harness-mcp:vX.Y.Z`), Entra token with scope `Jobs.Run` and app role `Jobs.Operator`; the app registration is prepared for OAuth connectors. Users of another tenant sign in with an app registration in their tenant that the server trusts in addition (`ENTRA_EXTRA_APPS`). Microsoft 365 Copilot Cowork reaches the server through the plugin in `cowork/`: it finds a feature request in mail, structures it and, after approval, calls `start_job`.

## Observability and the optimizer loop

```mermaid
flowchart LR
  R["run_agent.py (any consumer)"] -->|"OTel spans<br/>rb-harness-&lt;role&gt; · harness.version"| AI[App Insights]
  AI --> F["Foundry External Agents<br/>trace evals (LLM judge)"]
  AI --> IN["foundry.py insights<br/>+ replay of consumer eval cases"]
  F --> IN
  IN --> IS["Issue 'Harness verbessern'<br/>harness:insights (this repo)"]
  IS --> O["harness-optimizer<br/>PR here · harness:optimize"]
  O --> G[ci.yml + human review] --> RL["release.yml → vX.Y.Z"] --> CB[consumers bump the pin]
```

- **Traces.** `runner/telemetry.py` tags each agent call with `gen_ai.agent.id=rb-harness-<role>` (prefix: `HARNESS_AGENT_ID_PREFIX`), `harness.version`, backend, outcome, guard violations and eval case, and exports to App Insights (`APPLICATIONINSIGHTS_CONNECTION_STRING`). Without the secret the runner works unchanged.
- **Insights.** `runner/foundry.py insights` combines Foundry judges (`task_adherence`, `intent_resolution`), KQL metrics per agent, and the replay eval over the consumers' cases (`AGENT_REPLAY_REPOS`).
- **Optimizer.** `harness-optimize.yml` in this repo (Mondays or manually) clones the consumer repos read-only, writes insights, opens **one** issue and runs `run_agent.py optimize`. The optimizer may only change `harness_files` from [.github/agent-harness.yml](.github/agent-harness.yml) (`agents/`, `skills/`, `templates/`, `evals/README.md`, `HARNESS.md`), at most `opt_max_files`. Never runner, eval scripts, workflows or Terraform. It is prepared but needs the Azure variables and an OIDC subject for this repo (`extra_github_subjects` in the `agent-sandbox` module).
- **Consumers** can still run their own optimizer for layers (b) and (c) with their `harness_files`.

## Versioning

- SemVer tags `vX.Y.Z` (immutable) plus a moving major tag `vX`. Consumers should pin `vX.Y.Z`.
- **Patch:** fixes in wording, runner bugs. **Minor:** new skills, guards or options with safe defaults; optimizer PRs. **Major:** breaking changes to agent roles, config keys, workflow inputs or the eval format.
- Release: bump `plugin.json`, `marketplace.json` and `CHANGELOG.md` in a PR, merge, then run `release.yml` with the version. It checks the versions, builds the image in ACR (`az acr build`, Azure OIDC, repo variable `SANDBOX_ACR`), tags `vX.Y.Z`, moves `vX` and creates the GitHub Release. The harness repo needs the `agent-sandbox` OIDC subject (`extra_github_subjects`) and the variables `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `SANDBOX_ACR`.
- `v1.0.0` corresponds to `harness-v1.0`+ in `LaetitiaMa1410/claude-apps-gateway-azure` (see [CHANGELOG](CHANGELOG.md)).
