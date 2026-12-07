variable "prefix" {
  description = "Name prefix (same as modules/agent-jobs)"
  type        = string
  default     = "agent-jobs"
}

variable "resource_group_name" {
  type = string
}

variable "location" {
  type = string
}

variable "environment_id" {
  description = "Container Apps environment of modules/agent-jobs (output environment_id)"
  type        = string
}

variable "environment_default_domain" {
  description = "Default domain of that environment (output environment_default_domain)"
  type        = string
}

variable "job_id" {
  description = "ARM id of the runner job (output job_id)"
  type        = string
}

variable "acr_id" {
  type = string
}

variable "acr_login_server" {
  type = string
}

variable "mcp_version" {
  description = "Tag of <acr>/agent-harness-mcp (must exist at apply time)"
  type        = string
}

variable "runner_version" {
  description = "Default runner image tag that start_job pins (AGENT_HARNESS_VERSION)"
  type        = string
}

variable "allowed_repos" {
  description = "Repo allowlist of start_job (AGENT_ALLOWED_REPOS)"
  type        = list(string)
  default     = ["LaetitiaMa1410/claude-apps-gateway-azure"]
}

variable "requested_by" {
  description = "GitHub login recorded as requester; needs write access to the repos (AGENT_REQUESTED_BY)"
  type        = string
  default     = "LaetitiaMa1410"
}

variable "extra_entra_apps" {
  description = "App registrations of other tenants the server trusts in addition (ENTRA_EXTRA_APPS), as \"<tenant>:<client>\". See modules/agent-jobs-mcp-tenant-app."
  type        = list(string)
  default     = []
}

variable "user_object_ids" {
  description = "Entra users/groups that get the app role Jobs.Operator (only they can get a token)"
  type        = list(string)
  default     = []
}

variable "preauthorized_client_ids" {
  description = "Clients that may request Jobs.Run without a consent prompt. Default: Azure CLI (for tests with az account get-access-token)"
  type        = list(string)
  default     = ["04b07795-8ddb-461a-bbee-02f9e1bf7b46"]
}

variable "oauth_redirect_uris" {
  description = "Web redirect URIs for OAuth connectors that use this app registration as client (with a client secret you create yourself). Defaults: Claude (Cowork / claude.ai connectors) and Microsoft 365 Copilot (Teams developer portal OAuth registration)."
  type        = list(string)
  nullable    = false # null from the caller = these defaults
  default = [
    "https://claude.ai/api/mcp/auth_callback",
    "https://claude.com/api/mcp/auth_callback",
    "https://teams.microsoft.com/api/platform/v1.0/oAuthRedirect",
  ]
}
