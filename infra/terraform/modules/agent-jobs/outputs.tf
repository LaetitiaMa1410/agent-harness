# Settings for the MCP server (mcp/README.md).
output "mcp_settings" {
  value = {
    AGENT_JOB_ID      = azurerm_container_app_job.runner.id
    AGENT_RUNNER_REPO = "${var.acr_login_server}/agent-harness-runner"
  }
}

# Inputs for modules/agent-jobs-mcp (hosted MCP server in the same environment).
output "environment_id" {
  value = azurerm_container_app_environment.this.id
}

output "environment_default_domain" {
  value = azurerm_container_app_environment.this.default_domain
}

output "job_id" {
  value = azurerm_container_app_job.runner.id
}
