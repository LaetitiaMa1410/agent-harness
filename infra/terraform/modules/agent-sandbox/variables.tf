variable "subscription_id" {
  description = "Subscription for the agent sandbox stack"
  type        = string
}

variable "location" {
  description = "Region; must support Microsoft.App/sandboxGroups"
  type        = string
  default     = "swedencentral"
}

variable "prefix" {
  description = "Name prefix for all resources"
  type        = string
  default     = "agent-sandbox"
}

variable "github_repo" {
  description = "owner/name of the consumer repo whose agent workflows may log in via OIDC"
  type        = string
}

variable "github_oidc_repo" {
  description = "Repo part of the OIDC subject. Repos with immutable-ID subjects use owner@OWNER_ID/name@REPO_ID (see the subject in the azure/login error); null = github_repo"
  type        = string
  default     = null
}

variable "extra_github_subjects" {
  description = "More OIDC repo parts (same environment) that may log in, e.g. the agent-harness repo for harness-optimize: [\"LaetitiaMa1410@214464354/agent-harness@1486854491\"]"
  type        = list(string)
  default     = []
}

variable "github_environment" {
  description = "GitHub environment used by agent workflows (OIDC subject)"
  type        = string
  default     = "agent-sandbox"
}

variable "operator_object_ids" {
  description = "Extra principals (e.g. your user) that may create sandboxes locally for spikes"
  type        = list(string)
  default     = []
}
