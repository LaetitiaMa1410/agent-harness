# Hosted MCP server of the job service (mcp/server.py) next to the runner job of modules/agent-jobs.
# Auth: the server validates Entra v2 access tokens itself (mcp/entra_auth.py) and serves the OAuth
# protected-resource metadata, so MCP clients discover Entra. No Easy Auth: it would hide that metadata.
# No secrets in this module: the server reads the GitHub App key from the job's secrets at runtime.
locals {
  name       = "${var.prefix}-mcp"
  fqdn       = "${local.name}.${var.environment_default_domain}"
  public_url = "https://${local.fqdn}/mcp"
}

data "azuread_client_config" "current" {}

# ── Entra app registration (resource + optional OAuth client for connectors) ───
resource "random_uuid" "scope" {}

resource "random_uuid" "role" {}

resource "azuread_application" "mcp" {
  display_name     = "${local.name} (agent-harness job service)"
  owners           = [data.azuread_client_config.current.object_id]
  sign_in_audience = "AzureADMyOrg"

  api {
    requested_access_token_version = 2

    oauth2_permission_scope {
      id                         = random_uuid.scope.result
      value                      = "Jobs.Run"
      type                       = "User"
      enabled                    = true
      admin_consent_display_name = "Start and inspect agent-harness jobs"
      admin_consent_description  = "Start agent runs (issue, spec, PRs) on allowlisted repos and read their status."
      user_consent_display_name  = "Start and inspect agent-harness jobs"
      user_consent_description   = "Start agent runs on allowlisted repos in your name and read their status."
    }
  }

  # The authorization: only users with this role get past mcp/entra_auth.py (ROLE).
  app_role {
    id                   = random_uuid.role.result
    value                = "Jobs.Operator" # must differ from the scope value (azuread provider check)
    display_name         = "Job service user"
    description          = "May start, inspect and cancel agent-harness jobs."
    allowed_member_types = ["User"]
    enabled              = true
  }

  web {
    redirect_uris = var.oauth_redirect_uris
  }

  lifecycle {
    ignore_changes = [identifier_uris] # managed by azuread_application_identifier_uri
  }
}

resource "azuread_application_identifier_uri" "mcp" {
  application_id = azuread_application.mcp.id
  identifier_uri = "api://${azuread_application.mcp.client_id}"
}

resource "azuread_application_pre_authorized" "clients" {
  for_each = toset(var.preauthorized_client_ids)

  application_id       = azuread_application.mcp.id
  authorized_client_id = each.value
  permission_ids       = [random_uuid.scope.result]
}

resource "azuread_service_principal" "mcp" {
  client_id                    = azuread_application.mcp.client_id
  app_role_assignment_required = true # unassigned users get no token at all
  owners                       = [data.azuread_client_config.current.object_id]
}

resource "azuread_app_role_assignment" "users" {
  for_each = toset(var.user_object_ids)

  app_role_id         = random_uuid.role.result
  principal_object_id = each.value
  resource_object_id  = azuread_service_principal.mcp.object_id
}

# ── Server identity: pull its image, start/stop executions, read the job secrets ─
resource "azurerm_user_assigned_identity" "mcp" {
  name                = "${local.name}-uami"
  resource_group_name = var.resource_group_name
  location            = var.location
}

resource "azurerm_role_assignment" "mcp_acr_pull" {
  scope                = var.acr_id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_user_assigned_identity.mcp.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_role_assignment" "mcp_job_operator" {
  scope                = var.job_id
  role_definition_name = "Container Apps Jobs Operator"
  principal_id         = azurerm_user_assigned_identity.mcp.principal_id
  principal_type       = "ServicePrincipal"
}

# ── Container App ─────────────────────────────────────────────────────────────
resource "azurerm_container_app" "mcp" {
  name                         = local.name
  resource_group_name          = var.resource_group_name
  container_app_environment_id = var.environment_id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.mcp.id]
  }

  registry {
    server   = var.acr_login_server
    identity = azurerm_user_assigned_identity.mcp.id
  }

  ingress {
    external_enabled = true
    target_port      = 8000
    transport        = "auto"

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = 0
    max_replicas = 2

    container {
      name   = "mcp"
      image  = "${var.acr_login_server}/agent-harness-mcp:${var.mcp_version}"
      cpu    = 0.25
      memory = "0.5Gi"

      dynamic "env" {
        for_each = {
          AZURE_CLIENT_ID       = azurerm_user_assigned_identity.mcp.client_id
          ENTRA_TENANT_ID       = data.azuread_client_config.current.tenant_id
          ENTRA_CLIENT_ID       = azuread_application.mcp.client_id
          MCP_PUBLIC_URL        = local.public_url
          AGENT_JOB_ID          = var.job_id
          AGENT_RUNNER_REPO     = "${var.acr_login_server}/agent-harness-runner"
          AGENT_HARNESS_VERSION = var.runner_version
          AGENT_ALLOWED_REPOS   = join(" ", var.allowed_repos)
          AGENT_REQUESTED_BY    = var.requested_by
          ENTRA_EXTRA_APPS      = join(" ", var.extra_entra_apps)
        }
        content {
          name  = env.key
          value = env.value
        }
      }

      liveness_probe {
        transport = "HTTP"
        path      = "/healthz"
        port      = 8000
      }
    }
  }

  depends_on = [azurerm_role_assignment.mcp_acr_pull]
}
