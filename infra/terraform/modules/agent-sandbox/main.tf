locals {
  # Built-in data-plane role for sandbox groups (create/exec/delete sandboxes, group secrets, disk images).
  sandbox_role_id = "/subscriptions/${var.subscription_id}/providers/Microsoft.Authorization/roleDefinitions/c24cf47c-5077-412d-a19c-45202126392c"
  acr_name        = substr(replace("${var.prefix}${random_string.acr.result}", "-", ""), 0, 50)
}

resource "random_string" "acr" {
  length  = 6
  upper   = false
  special = false
}

resource "azurerm_resource_group" "this" {
  name     = "rg-${var.prefix}"
  location = var.location
}

# ── Agent image registry ─────────────────────────────────────────────────────
resource "azurerm_container_registry" "this" {
  name                = local.acr_name
  resource_group_name = azurerm_resource_group.this.name
  location            = var.location
  sku                 = "Basic"
  admin_enabled       = false
}

# Identity the sandbox group uses to pull the agent image into a disk image.
resource "azurerm_user_assigned_identity" "group" {
  name                = "${var.prefix}-uami"
  resource_group_name = azurerm_resource_group.this.name
  location            = var.location
}

resource "azurerm_role_assignment" "group_acr_pull" {
  scope                = azurerm_container_registry.this.id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_user_assigned_identity.group.principal_id
  principal_type       = "ServicePrincipal"
}

# ── Sandbox group (preview, not yet in azurerm) ──────────────────────────────
resource "azapi_resource" "sandbox_group" {
  type      = "Microsoft.App/sandboxGroups@2026-02-01-preview"
  name      = "${var.prefix}-${var.location}"
  parent_id = azurerm_resource_group.this.id
  location  = var.location

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.group.id]
  }

  body = {
    properties = {
      imageRegistryCredentials = [{
        server   = azurerm_container_registry.this.login_server
        identity = azurerm_user_assigned_identity.group.id
      }]
    }
  }

  schema_validation_enabled = false
  response_export_values    = ["id"]
  depends_on                = [azurerm_role_assignment.group_acr_pull]
}

# ── GitHub Actions identity (OIDC, no client secret) ─────────────────────────
data "azuread_client_config" "current" {}

# Tenants like FDPO only let app owners add SPs/credentials, so the creator is set as owner.
resource "azuread_application" "gha" {
  display_name = "${var.prefix}-github-actions"
  owners       = [data.azuread_client_config.current.object_id]
}

resource "azuread_service_principal" "gha" {
  client_id = azuread_application.gha.client_id
  owners    = [data.azuread_client_config.current.object_id]
}

resource "azuread_application_federated_identity_credential" "gha_env" {
  application_id = azuread_application.gha.id
  display_name   = "gha-${var.github_environment}"
  issuer         = "https://token.actions.githubusercontent.com"
  subject        = "repo:${coalesce(var.github_oidc_repo, var.github_repo)}:environment:${var.github_environment}"
  audiences      = ["api://AzureADTokenExchange"]
}

resource "azuread_application_federated_identity_credential" "gha_extra" {
  for_each = toset(var.extra_github_subjects)

  application_id = azuread_application.gha.id
  display_name   = "gha-${var.github_environment}-${substr(sha1(each.value), 0, 8)}"
  issuer         = "https://token.actions.githubusercontent.com"
  subject        = "repo:${each.value}:environment:${var.github_environment}"
  audiences      = ["api://AzureADTokenExchange"]
}

resource "azurerm_role_assignment" "gha_sandbox_data_owner" {
  scope              = azapi_resource.sandbox_group.id
  role_definition_id = local.sandbox_role_id
  principal_id       = azuread_service_principal.gha.object_id
  principal_type     = "ServicePrincipal"
}

resource "azurerm_role_assignment" "operator_sandbox_data_owner" {
  for_each = toset(var.operator_object_ids)

  scope              = azapi_resource.sandbox_group.id
  role_definition_id = local.sandbox_role_id
  principal_id       = each.value
}

resource "azurerm_role_assignment" "gha_acr_push" {
  scope                = azurerm_container_registry.this.id
  role_definition_name = "AcrPush"
  principal_id         = azuread_service_principal.gha.object_id
  principal_type       = "ServicePrincipal"
}

# `az acr build` (quick tasks) for the runner image (harness release.yml) and agent images (agent-image.yml).
resource "azurerm_role_assignment" "gha_acr_tasks" {
  scope                = azurerm_container_registry.this.id
  role_definition_name = "Container Registry Tasks Contributor"
  principal_id         = azuread_service_principal.gha.object_id
  principal_type       = "ServicePrincipal"
}
