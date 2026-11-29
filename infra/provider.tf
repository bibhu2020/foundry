terraform {
  required_version = ">= 1.6.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
    azapi = {
      source  = "Azure/azapi"
      version = "~> 2.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  # State stays on local disk. azd keeps it at .azure/<env>/infra/terraform.tfstate,
  # which .gitignore excludes.
  backend "local" {}
}

provider "azurerm" {
  features {
    resource_group {
      prevent_deletion_if_contains_resources = false
    }
  }
  # azurerm v4 requires an explicit subscription; azd supplies it via main.tfvars.json
  subscription_id = var.subscription_id
}

provider "azapi" {
  subscription_id = var.subscription_id
}
