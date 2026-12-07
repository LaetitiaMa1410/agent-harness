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

# ── Hosted MCP server (remote MCP, Entra sign-in) ─────────────────────────────
variable "mcp_version" {
  description = "Tag of <acr>/agent-harness-mcp (built by release.yml; must exist at apply time)"
  type        = string
  default     = "v1.3.0"
}

variable "mcp_default_harness_version" {
  description = "Runner image tag that start_job pins when the caller gives no harness_version"
  type        = string
  default     = "v1.1.0"
}

variable "mcp_user_object_ids" {
  description = "Entra users/groups with the app role Jobs.Operator. Default: operator_object_ids"
  type        = list(string)
  default     = null
}

variable "extra_entra_apps" {
  description = "Other tenants' app registrations the MCP server trusts (\"<tenant>:<client>\", output extra_entra_app of agent-jobs-tenant)"
  type        = list(string)
  default     = []
}

variable "oauth_redirect_uris" {
  description = "OAuth redirect URIs for later connectors (Cowork, M365 Copilot). null = module defaults"
  type        = list(string)
  default     = null
}

module "agent_jobs_mcp" {
  source                     = "../modules/agent-jobs-mcp"
  resource_group_name        = var.sandbox_resource_group
  location                   = data.azurerm_container_registry.sandbox.location
  environment_id             = module.agent_jobs.environment_id
  environment_default_domain = module.agent_jobs.environment_default_domain
  job_id                     = module.agent_jobs.job_id
  acr_id                     = data.azurerm_container_registry.sandbox.id
  acr_login_server           = data.azurerm_container_registry.sandbox.login_server
  mcp_version                = var.mcp_version
  runner_version             = var.mcp_default_harness_version
  user_object_ids            = coalesce(var.mcp_user_object_ids, var.operator_object_ids)
  oauth_redirect_uris        = var.oauth_redirect_uris
  extra_entra_apps           = var.extra_entra_apps
}

output "mcp_url" {
  value = module.agent_jobs_mcp.mcp_url
}

output "mcp_entra" {
  value = module.agent_jobs_mcp.entra
}
