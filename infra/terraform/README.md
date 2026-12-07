# Terraform modules

Optional Azure infrastructure for the harness. Modules only: no provider or backend blocks.
The consumer calls them from its own root and configures `azurerm`, `azapi`, `azuread` and `random`.

| Module | What |
|---|---|
| `modules/agent-sandbox` | ACA sandbox group, ACR (also holds the runner image), user-assigned identity, GitHub Actions OIDC app (`AZURE_CLIENT_ID`), roles (incl. Container Registry Tasks Contributor for `az acr build`). Needed for `AGENT_BACKEND=aca-sandbox`. |
| `modules/agent-observability` | App Insights + Log Analytics for agent traces, storage for Foundry evals, roles on an existing Foundry project. Needed for traces and `harness-optimize`. |

```hcl
module "agent_sandbox" {
  source           = "github.com/LaetitiaMa1410/agent-harness//infra/terraform/modules/agent-sandbox?ref=v1.0.0"
  subscription_id  = var.subscription_id
  github_repo      = "owner/consumer"
  github_oidc_repo = "owner@OWNER_ID/consumer@REPO_ID" # if the repo uses immutable-ID OIDC subjects
  # harness-optimize in the harness repo logs in with the same identity:
  extra_github_subjects = ["LaetitiaMa1410@214464354/agent-harness@1486854491"]
}

module "agent_observability" {
  source                  = "github.com/LaetitiaMa1410/agent-harness//infra/terraform/modules/agent-observability?ref=v1.0.0"
  subscription_id         = var.subscription_id
  prefix                  = "rb-harness" # keep existing resource names
  foundry_resource_group  = "..."
  foundry_account         = "..."
  foundry_project         = "..."
  judge_deployment        = "..."
  gha_principal_object_id = module.agent_sandbox.gha_principal_object_id
}

output "github_variables" { value = merge(module.agent_sandbox.github_variables, module.agent_observability.github_variables) }
```

Static checks only: `terraform fmt -check -recursive infra/terraform` and `init -backend=false && validate` per module (CI does both). Never apply from an agent.

These modules are copies of the roots in `claude-apps-gateway-azure` (`infra/terraform/agent-sandbox`, `agent-observability`). That repo keeps its roots for now; moving it to the modules needs `moved {}` blocks.
