# Copy these into GitHub repo variables (Settings → Secrets and variables → Actions → Variables).
output "github_variables" {
  value = {
    AZURE_CLIENT_ID        = azuread_application.gha.client_id
    AZURE_TENANT_ID        = azuread_service_principal.gha.application_tenant_id
    AZURE_SUBSCRIPTION_ID  = var.subscription_id
    SANDBOX_RG             = azurerm_resource_group.this.name
    SANDBOX_GROUP          = azapi_resource.sandbox_group.name
    SANDBOX_REGION         = var.location
    SANDBOX_ACR            = azurerm_container_registry.this.login_server
    SANDBOX_UAMI_CLIENT_ID = azurerm_user_assigned_identity.group.client_id
  }
}

output "gha_principal_object_id" {
  description = "GitHub Actions OIDC service principal; input of the agent-observability module"
  value       = azuread_service_principal.gha.object_id
}
