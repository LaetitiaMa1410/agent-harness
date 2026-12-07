variable "location" {
  description = "Region of the job environment"
  type        = string
  default     = "swedencentral"
}

variable "prefix" {
  description = "Name prefix for all resources"
  type        = string
  default     = "agent-jobs"
}

variable "resource_group_name" {
  description = "Existing resource group (e.g. the agent-sandbox one)"
  type        = string
}

variable "acr_id" {
  description = "Resource ID of the ACR that holds agent-harness-runner (agent-sandbox module)"
  type        = string
}

variable "acr_login_server" {
  description = "Login server of that ACR, e.g. myacr.azurecr.io"
  type        = string
}

variable "runner_version" {
  description = "Default runner image tag; start_job can override it per execution"
  type        = string
  default     = "v1.1.0"
}

variable "replica_timeout_s" {
  description = "Max run time of one job execution (planner + all dev tasks)"
  type        = number
  default     = 7200
}

variable "operator_object_ids" {
  description = "Principals that start/stop executions and read the job secrets (e.g. your user, later the MCP server identity)"
  type        = list(string)
  default     = []
}
