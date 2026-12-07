# Settings for the MCP server (mcp/README.md).
output "mcp_settings" {
  value = {
    AGENT_JOB_ID      = azurerm_container_app_job.runner.id
    AGENT_RUNNER_REPO = "${var.acr_login_server}/agent-harness-runner"
  }
}
