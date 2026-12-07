output "mcp_url" {
  description = "MCP endpoint (streamable HTTP)"
  value       = local.public_url
}

output "entra" {
  description = "For MCP clients: tenant, app (client) id and the scope to request"
  value = {
    tenant_id = data.azuread_client_config.current.tenant_id
    client_id = azuread_application.mcp.client_id
    scope     = "api://${azuread_application.mcp.client_id}/Jobs.Run"
  }
}
