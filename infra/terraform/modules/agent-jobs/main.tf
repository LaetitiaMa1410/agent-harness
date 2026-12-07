# Module: the caller configures the providers and the backend. State contains no secrets: the job's
# secrets are placeholders here; mcp/setup_secrets.py sets the real values through the ARM control plane.
# Why not Key Vault: tenants that force publicNetworkAccess=Disabled on vaults (policy) would need a
# VNet + private endpoint for the job and VPN for the MCP server; job secrets avoid both.
locals {
  # job secret name -> env var in the runner container
  secrets = {
    github-app-id          = "GITHUB_APP_ID"
    github-app-private-key = "GITHUB_APP_PRIVATE_KEY"
    copilot-github-token   = "COPILOT_GITHUB_TOKEN"
  }
}

resource "azurerm_user_assigned_identity" "job" {
  name                = "${var.prefix}-uami"
  resource_group_name = var.resource_group_name
  location            = var.location
}

resource "azurerm_role_assignment" "job_acr_pull" {
  scope                = var.acr_id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_user_assigned_identity.job.principal_id
  principal_type       = "ServicePrincipal"
}

# ── Job environment ──────────────────────────────────────────────────────────
resource "azurerm_log_analytics_workspace" "this" {
  name                = "log-${var.prefix}"
  resource_group_name = var.resource_group_name
  location            = var.location
  sku                 = "PerGB2018"
  retention_in_days   = 30
}

resource "azurerm_container_app_environment" "this" {
  name                       = "cae-${var.prefix}"
  resource_group_name        = var.resource_group_name
  location                   = var.location
  logs_destination           = "log-analytics"
  log_analytics_workspace_id = azurerm_log_analytics_workspace.this.id

  workload_profile {
    name                  = "Consumption"
    workload_profile_type = "Consumption"
  }
}

# One execution = one task: issue → planner → dev per task → PRs (runner/job.py).
# start_job (mcp/) overrides image tag and env per execution.
resource "azurerm_container_app_job" "runner" {
  name                         = "${var.prefix}-runner"
  resource_group_name          = var.resource_group_name
  location                     = var.location
  container_app_environment_id = azurerm_container_app_environment.this.id
  workload_profile_name        = "Consumption" # Azure sets it anyway; declared to avoid a diff
  replica_timeout_in_seconds   = var.replica_timeout_s
  replica_retry_limit          = 0

  manual_trigger_config {
    parallelism              = 1
    replica_completion_count = 1
  }

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.job.id]
  }

  registry {
    server   = var.acr_login_server
    identity = azurerm_user_assigned_identity.job.id
  }

  dynamic "secret" {
    for_each = local.secrets
    content {
      name  = secret.key
      value = "unset"
    }
  }

  template {
    container {
      name    = "runner"
      image   = "${var.acr_login_server}/agent-harness-runner:${var.runner_version}"
      cpu     = 2
      memory  = "4Gi"
      command = ["python3", "/opt/agent-harness/runner/job.py"]

      dynamic "env" {
        for_each = local.secrets
        content {
          name        = env.value
          secret_name = env.key
        }
      }
    }
  }

  lifecycle {
    # Real secret values are set outside Terraform (mcp/setup_secrets.py); the image tag is pinned per execution.
    ignore_changes = [secret]
  }
  depends_on = [azurerm_role_assignment.job_acr_pull]
}

# start/stop executions and listSecrets (the MCP server reads the GitHub App key from the job).
resource "azurerm_role_assignment" "operator_job" {
  for_each = toset(var.operator_object_ids)

  scope                = azurerm_container_app_job.runner.id
  role_definition_name = "Container Apps Jobs Operator"
  principal_id         = each.value
}
