output "github_variables" {
  description = "Set as GitHub repo variables (gh variable set)"
  value = {
    FOUNDRY_PROJECT_ENDPOINT = data.azapi_resource.foundry_project.output.properties.endpoints["AI Foundry API"]
    FOUNDRY_JUDGE_DEPLOYMENT = data.azapi_resource.judge.name
    APPINSIGHTS_RESOURCE_ID  = azurerm_application_insights.this.id
    LOG_ANALYTICS_WORKSPACE  = azurerm_log_analytics_workspace.this.workspace_id
  }
}

output "applicationinsights_connection_string" {
  description = "Set as GitHub repo secret APPLICATIONINSIGHTS_CONNECTION_STRING"
  value       = azurerm_application_insights.this.connection_string
  sensitive   = true
}
