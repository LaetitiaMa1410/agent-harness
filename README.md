# agent-harness

Versioned agent harness for GitHub Copilot CLI: agents and skills as a **Copilot CLI plugin**, a **runner image**, and **reusable workflows**. Repos consume it at a pinned version and keep only their own knowledge (AGENTS.md, domain skills, eval cases).

```bash
# Plugin (interactive use)
copilot plugin marketplace add LaetitiaMa1410/agent-harness#v1.1.0
copilot plugin install agent-harness@agent-harness
copilot --agent agent-harness:planner

# Job service: task -> ACA job -> PR, as MCP server or CLI (see mcp/README.md)
#   python3 mcp/agent_jobs.py start --repo owner/repo --task "..."
#   hosted on ACA with Entra sign-in: infra/terraform/agent-jobs (module agent-jobs-mcp)

# Runner image in ACR (built by release.yml with az acr build), e.g. as an ACA job or sandbox:
#   image   <SANDBOX_ACR>/agent-harness-runner:v1.1.0
#   command python3 /opt/agent-harness/runner/run_agent.py plan --issue 1 --actor someone
```

```yaml
# Consumer workflow
jobs:
  run:
    if: github.event.label.name == 'agent:run' && !github.event.issue.pull_request
    uses: LaetitiaMa1410/agent-harness/.github/workflows/agent-run.yml@v1.1.0
    permissions: { contents: write, pull-requests: write, issues: write, actions: write, copilot-requests: write, id-token: write }
    secrets: inherit
```

Details: [HARNESS.md](HARNESS.md). Evals: [evals/README.md](evals/README.md). Job service: [mcp/README.md](mcp/README.md). Terraform: [infra/terraform/README.md](infra/terraform/README.md).

## Development

```bash
python3 -m pytest -q runner evals mcp cowork # needs pytest, pyyaml, mcp/requirements.txt
python3 evals/lint_harness.py .       # plugin layout
python3 evals/lint_harness.py ../consumer   # consumer layout
terraform fmt -check -recursive infra/terraform
```
