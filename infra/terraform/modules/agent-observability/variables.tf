variable "subscription_id" {
  description = "Subscription that holds the Foundry account and the observability resources"
  type        = string
}

variable "location" {
  description = "Region for App Insights / Log Analytics (same as the Foundry account)"
  type        = string
  default     = "swedencentral"
}

variable "prefix" {
  description = "Name prefix for created resources"
  type        = string
  default     = "agent-harness"
}

variable "foundry_resource_group" {
  description = "Resource group of the existing Foundry account (not managed here)"
  type        = string
}

variable "foundry_account" {
  description = "Existing Foundry (AIServices) account name"
  type        = string
}

variable "foundry_project" {
  description = "Existing Foundry project name"
  type        = string
}

variable "judge_deployment" {
  description = "Existing model deployment used as eval judge (deployed manually, only referenced)"
  type        = string
}

variable "gha_principal_object_id" {
  description = "Object id of the GitHub Actions OIDC service principal (agent-sandbox stack: azuread_service_principal.gha)"
  type        = string
}
