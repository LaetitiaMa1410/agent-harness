terraform {
  required_version = ">= 1.9"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.12"
    }
  }
}

# Local state (no secrets in it, see the module). Keep terraform.tfstate next to this file.
provider "azurerm" {
  features {}
  subscription_id = var.subscription_id
}
