# App registration in ANOTHER tenant (e.g. a demo tenant) that the hosted MCP server trusts in addition to its
# own (ENTRA_EXTRA_APPS="<tenant>:<client>", variable extra_entra_apps of modules/agent-jobs-mcp).
# Same scope and role names as the primary registration; tokens are checked against this tenant only.
# No client secret here: create it for the connector by hand so it never lands in Terraform state.
data "azuread_client_config" "current" {}

resource "random_uuid" "scope" {}

resource "random_uuid" "role" {}

resource "azuread_application" "this" {
  display_name     = var.display_name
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

  app_role {
    id                   = random_uuid.role.result
    value                = "Jobs.Operator"
    display_name         = "Job service user"
    description          = "May start, inspect and cancel agent-harness jobs."
    allowed_member_types = ["User"]
    enabled              = true
  }

  web {
    redirect_uris = var.oauth_redirect_uris
  }

  lifecycle {
    ignore_changes = [identifier_uris]
  }
}

resource "azuread_application_identifier_uri" "this" {
  application_id = azuread_application.this.id
  identifier_uri = "api://${azuread_application.this.client_id}"
}

resource "azuread_application_pre_authorized" "clients" {
  for_each = toset(var.preauthorized_client_ids)

  application_id       = azuread_application.this.id
  authorized_client_id = each.value
  permission_ids       = [random_uuid.scope.result]
}

resource "azuread_service_principal" "this" {
  client_id                    = azuread_application.this.client_id
  app_role_assignment_required = true
  owners                       = [data.azuread_client_config.current.object_id]
}

resource "azuread_app_role_assignment" "users" {
  for_each = toset(var.user_object_ids)

  app_role_id         = random_uuid.role.result
  principal_object_id = each.value
  resource_object_id  = azuread_service_principal.this.object_id
}
