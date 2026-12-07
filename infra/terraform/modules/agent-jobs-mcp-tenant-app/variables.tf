variable "display_name" {
  type    = string
  default = "agent-harness job service"
}

variable "user_object_ids" {
  description = "Users/groups of this tenant with the app role Jobs.Operator"
  type        = list(string)
}

variable "preauthorized_client_ids" {
  description = "Clients that may request Jobs.Run without consent. Default: Azure CLI (tests)"
  type        = list(string)
  default     = ["04b07795-8ddb-461a-bbee-02f9e1bf7b46"]
}

variable "oauth_redirect_uris" {
  description = "Redirect URIs of the connectors that use this registration as OAuth client"
  type        = list(string)
  nullable    = false
  default = [
    "https://teams.microsoft.com/api/platform/v1.0/oAuthRedirect",
    "https://claude.ai/api/mcp/auth_callback",
    "https://claude.com/api/mcp/auth_callback",
  ]
}
