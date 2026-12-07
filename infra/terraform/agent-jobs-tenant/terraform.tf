terraform {
  required_version = ">= 1.9"

  required_providers {
    azuread = {
      source  = "hashicorp/azuread"
      version = "~> 3.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

# Signed in to the OTHER tenant, e.g. with a separate CLI profile:
#   AZURE_CONFIG_DIR=~/.azure-<tenant> az login --tenant <tenant> --allow-no-subscriptions
#   AZURE_CONFIG_DIR=~/.azure-<tenant> terraform apply
# Local state (no secrets in it). Keep terraform.tfstate next to this file.
provider "azuread" {
  tenant_id = var.tenant_id
}
