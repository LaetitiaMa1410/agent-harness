# Job service of the harness itself (start_job in mcp/). Reuses the ACR of the agent-sandbox stack.
variable "subscription_id" {
  type = string
}

variable "sandbox_resource_group" {
  type    = string
  default = "rg-agent-sandbox"
}

variable "sandbox_acr" {
  description = "Name of the agent-sandbox ACR (holds agent-harness-runner)"
  type        = string
}

variable "runner_version" {
  description = "Default runner image tag (must exist in the ACR at apply time)"
  type        = string
  default     = "v1.1.0"
}

variable "operator_object_ids" {
  type    = list(string)
  default = []
}

data "azurerm_container_registry" "sandbox" {
  name                = var.sandbox_acr
  resource_group_name = var.sandbox_resource_group
}

module "agent_jobs" {
  source              = "../modules/agent-jobs"
  resource_group_name = var.sandbox_resource_group
  location            = data.azurerm_container_registry.sandbox.location
  acr_id              = data.azurerm_container_registry.sandbox.id
  acr_login_server    = data.azurerm_container_registry.sandbox.login_server
  runner_version      = var.runner_version
  operator_object_ids = var.operator_object_ids
}

output "mcp_settings" {
  value = module.agent_jobs.mcp_settings
}
