# Lets users of another tenant (e.g. a demo tenant with M365 Copilot Cowork) call the hosted MCP server with
# their own Entra sign-in. Then add output extra_entra_app to extra_entra_apps in infra/terraform/agent-jobs.
variable "tenant_id" {
  type = string
}

variable "user_object_ids" {
  description = "Users/groups of that tenant with the app role Jobs.Operator"
  type        = list(string)
}

variable "oauth_redirect_uris" {
  type    = list(string)
  default = null
}

module "app" {
  source              = "../modules/agent-jobs-mcp-tenant-app"
  user_object_ids     = var.user_object_ids
  oauth_redirect_uris = var.oauth_redirect_uris
}

output "tenant_app" {
  value = {
    tenant_id       = module.app.tenant_id
    client_id       = module.app.client_id
    scope           = module.app.scope
    extra_entra_app = module.app.extra_entra_app
  }
}
