# Microsoft 365 Copilot Cowork plugin

Cowork finds a feature request (for example in the user's mail), structures it and, after the user approves, hands it to the agent harness with `start_job`. The agent team (planner, dev, …) writes the spec, implements it and opens the PR. Cowork implements nothing itself.

```mermaid
flowchart LR
  M[Mail with feature request] --> C[Cowork + skill feature-request-handoff]
  C -->|user approves| S[start_job, Entra OAuth]
  S --> I[GitHub issue] --> J[ACA job: planner + dev] --> P[PR, human merges]
```

| File | What |
|---|---|
| `manifest.template.json` | M365 app manifest 1.29: `agentSkills` + `agentConnectors` (remote MCP server, `OAuthPluginVault`) |
| `skills/feature-request-handoff/SKILL.md` | Find → structure (title, description, acceptance criteria) → approval → `start_job` → report |
| `build.py` | Fills in URL and OAuth registration ID, checks the skill rules, generates the icons, writes the ZIP |

Tool annotations on the server make Cowork ask before `start_job` and `cancel`; `get_status` is read-only.

## Setup (once per tenant)

1. **App registration in the Cowork tenant.** Root `infra/terraform/agent-jobs-tenant` (scope `Jobs.Run`, app role `Jobs.Operator` for the Cowork users, redirect URI `https://teams.microsoft.com/api/platform/v1.0/oAuthRedirect`). If the tenant is the server's own tenant, use the app of `agent-jobs-mcp` instead.
2. **Trust it on the server.** `extra_entra_apps = ["<tenant>:<client>"]` in `infra/terraform/agent-jobs` → env `ENTRA_EXTRA_APPS` (see [mcp/README.md](../mcp/README.md#other-tenants-entra_extra_apps)).
3. **Client secret.** `az ad app credential reset --id <client> --append --display-name cowork --years 1` (in the tenant's az profile). Keep it out of Git and Terraform; it goes only into the next step.
4. **OAuth client registration.** [Teams Developer Portal](https://dev.teams.microsoft.com/tools/oauth-configuration) → Tools → OAuth client registration → New, signed in to the Cowork tenant:

   | Field | Value |
   |---|---|
   | Registration name | `agent-harness-jobs` |
   | Base URL | the MCP URL, `https://agent-jobs-mcp.<env domain>/mcp` |
   | Restrict usage by app | **Any Teams app** (an app-bound registration ends in 404 on tool calls) |
   | Client ID / secret | client id of step 1 / secret of step 3 |
   | Authorization endpoint | `https://login.microsoftonline.com/<tenant>/oauth2/v2.0/authorize` |
   | Token / refresh endpoint | `https://login.microsoftonline.com/<tenant>/oauth2/v2.0/token` |
   | Scope | `api://<client>/Jobs.Run offline_access` |
   | PKCE | on |

   Copy the **OAuth client registration ID**.
5. **Build the package.**

   ```bash
   python3 cowork/build.py --mcp-url https://agent-jobs-mcp.<env domain>/mcp --oauth-reference-id <registration ID>
   # -> dist/agent-harness-cowork-<version>.zip
   ```

6. **Upload.** [copilot.cloud.microsoft](https://copilot.cloud.microsoft) → Cowork → **Plugins** → **Add** → **Upload** → the ZIP (private to you; share from there). Or an admin uploads it in the Microsoft 365 admin center (Agents → upload custom app) to list it for the organization. Then open the plugin, connect **Agent Harness Jobs** and sign in (first time: consent to `Jobs.Run`).

Prerequisites: Microsoft 365 Copilot license with Cowork, custom plugins allowed by the admin (Agents → Settings), users with the app role `Jobs.Operator`.

## Use

> Schau in meinen Mails nach einem neuen Feature-Request für claude-apps-gateway-azure und übergib ihn an den Agent-Harness.

Cowork shows the structured request and asks for approval. After "ja" it calls `start_job` and shows the job id and the issue link; "Wie ist der Status?" calls `get_status` (lists the PRs once they exist).

## Privacy

The plugin sends only the approved request text to the MCP server. The server writes it into a GitHub issue of the allowlisted repo and records the signed-in user. No mail content beyond the approved text leaves Microsoft 365.

## Limits

- Tool calls must finish within 30 s; `start_job` returns after the issue is created and the job execution is started.
- Custom plugins don't run in Cowork mobile.
- The server's repo allowlist applies (today `LaetitiaMa1410/claude-apps-gateway-azure`).
