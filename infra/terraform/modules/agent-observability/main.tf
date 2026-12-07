# Phase 3 observability: Foundry measures the harness agents (External Agents + trace evals).
# The Foundry account, project and judge deployment already exist and are only referenced.

data "azapi_resource" "foundry_account" {
  type                   = "Microsoft.CognitiveServices/accounts@2025-06-01"
  name                   = var.foundry_account
  parent_id              = "/subscriptions/${var.subscription_id}/resourceGroups/${var.foundry_resource_group}"
  response_export_values = ["identity.principalId"]
}

data "azapi_resource" "foundry_project" {
  type                   = "Microsoft.CognitiveServices/accounts/projects@2025-06-01"
  name                   = var.foundry_project
  parent_id              = data.azapi_resource.foundry_account.id
  response_export_values = ["identity.principalId", "properties.endpoints"]
}

data "azapi_resource" "judge" {
  type      = "Microsoft.CognitiveServices/accounts/deployments@2025-06-01"
  name      = var.judge_deployment
  parent_id = data.azapi_resource.foundry_account.id
}

resource "azurerm_resource_group" "this" {
  name     = "rg-${var.prefix}-obs"
  location = var.location
}

resource "azurerm_log_analytics_workspace" "this" {
  name                = "log-${var.prefix}"
  resource_group_name = azurerm_resource_group.this.name
  location            = var.location
  sku                 = "PerGB2018"
  retention_in_days   = 30
  daily_quota_gb      = 1
}

resource "azurerm_application_insights" "this" {
  name                = "appi-${var.prefix}"
  resource_group_name = azurerm_resource_group.this.name
  location            = var.location
  workspace_id        = azurerm_log_analytics_workspace.this.id
  application_type    = "other"
}

# Connects App Insights to the Foundry project: the Agents/Tracing views and trace evals read from it.
# A project has one App Insights connection; this replaces any stale one in the portal view.
resource "azapi_resource" "appi_connection" {
  type      = "Microsoft.CognitiveServices/accounts/projects/connections@2025-06-01"
  name      = "appi-${var.prefix}"
  parent_id = data.azapi_resource.foundry_project.id
  body = {
    properties = {
      category      = "AppInsights"
      target        = azurerm_application_insights.this.id
      authType      = "ApiKey"
      isSharedToAll = false
      credentials   = { key = azurerm_application_insights.this.connection_string }
      metadata = {
        ApiType    = "Azure"
        ResourceId = azurerm_application_insights.this.id
      }
    }
  }
  schema_validation_enabled = false
}

locals {
  project_principal_id = data.azapi_resource.foundry_project.output.identity.principalId
  readers = {
    gha     = var.gha_principal_object_id
    project = local.project_principal_id
  }
}

# Trace evals (project MI) and the optimizer's KQL (GitHub Actions) read traces.
resource "azurerm_role_assignment" "appi_reader" {
  for_each             = local.readers
  scope                = azurerm_application_insights.this.id
  role_definition_name = "Reader"
  principal_id         = each.value
  principal_type       = "ServicePrincipal"
}

resource "azurerm_role_assignment" "law_reader" {
  for_each             = local.readers
  scope                = azurerm_log_analytics_workspace.this.id
  role_definition_name = "Log Analytics Reader"
  principal_id         = each.value
  principal_type       = "ServicePrincipal"
}

# GitHub Actions registers External Agents and runs evals (judge calls) in the project.
resource "azurerm_role_assignment" "gha_foundry_user" {
  scope                = data.azapi_resource.foundry_account.id
  role_definition_name = "Foundry User"
  principal_id         = var.gha_principal_object_id
  principal_type       = "ServicePrincipal"
}

# ── Eval storage ─────────────────────────────────────────────────────────────
# Foundry evals write temporary data to the account's storage connection. Entra-only (no shared keys);
# the account and project identities write with Storage Blob Data Contributor.
resource "azurerm_storage_account" "eval" {
  name                            = "st${replace(var.prefix, "-", "")}${substr(md5(var.subscription_id), 0, 8)}"
  resource_group_name             = azurerm_resource_group.this.name
  location                        = var.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  min_tls_version                 = "TLS1_2"
  shared_access_key_enabled       = false
  allow_nested_items_to_be_public = false
  default_to_oauth_authentication = true
}

resource "azurerm_role_assignment" "eval_blob" {
  for_each = {
    account = data.azapi_resource.foundry_account.output.identity.principalId
    project = local.project_principal_id
  }
  scope                = azurerm_storage_account.eval.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = each.value
  principal_type       = "ServicePrincipal"
}

# Account-wide storage connection (AAD auth), shared with the account's projects.
resource "azapi_resource" "storage_connection" {
  type      = "Microsoft.CognitiveServices/accounts/connections@2025-06-01"
  name      = azurerm_storage_account.eval.name
  parent_id = data.azapi_resource.foundry_account.id
  body = {
    properties = {
      category      = "AzureStorageAccount"
      target        = azurerm_storage_account.eval.primary_blob_endpoint
      authType      = "AAD"
      isSharedToAll = true
      metadata = {
        ApiType    = "Azure"
        ResourceId = azurerm_storage_account.eval.id
      }
    }
  }
  schema_validation_enabled = false
  depends_on                = [azurerm_role_assignment.eval_blob]
}
