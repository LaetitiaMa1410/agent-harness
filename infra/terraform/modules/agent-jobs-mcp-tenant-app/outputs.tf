output "tenant_id" {
  value = data.azuread_client_config.current.tenant_id
}

output "client_id" {
  value = azuread_application.this.client_id
}

output "scope" {
  value = "api://${azuread_application.this.client_id}/Jobs.Run"
}

output "extra_entra_app" {
  description = "Entry for extra_entra_apps of infra/terraform/agent-jobs"
  value       = "${data.azuread_client_config.current.tenant_id}:${azuread_application.this.client_id}"
}
