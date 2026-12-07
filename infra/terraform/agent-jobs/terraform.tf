terraform {
  required_version = ">= 1.9"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.12"
    }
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

# Local state (no secrets in it, see the module). Keep terraform.tfstate next to this file.
provider "azurerm" {
  features {}
  subscription_id = var.subscription_id
}

# Entra app registration of the hosted MCP server (modules/agent-jobs-mcp). Same tenant as the subscription.
provider "azuread" {}
