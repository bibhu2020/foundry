locals {
  # Short, deterministic-per-environment suffix so names are globally unique
  token = random_string.token.result

  tags = {
    "azd-env-name" = var.environment_name
  }

  search_name = "srch-${var.environment_name}-${local.token}"
  cosmos_name = "cosmos-${var.environment_name}-${local.token}"

  project_endpoint       = "https://${var.foundry_name}.services.ai.azure.com/api/projects/${var.project_name}"
  openai_endpoint        = "https://${var.foundry_name}.openai.azure.com/"
  search_endpoint        = "https://${local.search_name}.search.windows.net"
  search_connection_name = "aisearch-${local.token}"

  foundry_api = "2025-06-01"
}

data "azurerm_client_config" "current" {}

resource "random_string" "token" {
  length  = 6
  upper   = false
  special = false
  keepers = {
    env      = var.environment_name
    location = var.location
  }
}

# azd discovers the resource group via the azd-env-name tag (and the AZURE_RESOURCE_GROUP output)
resource "azurerm_resource_group" "rg" {
  name     = "foundry-${var.environment_name}"
  location = var.location
  tags     = merge(local.tags, { "true-name" = "foundry-${var.environment_name}" })
}

# =====================================================================
# Microsoft Foundry account + project
# =====================================================================
resource "azapi_resource" "foundry" {
  type      = "Microsoft.CognitiveServices/accounts@${local.foundry_api}"
  name      = var.foundry_name
  parent_id = azurerm_resource_group.rg.id
  location  = var.location
  tags      = merge(local.tags, { "true-name" = var.foundry_name })

  identity {
    type = "SystemAssigned"
  }

  body = {
    kind = "AIServices"
    sku  = { name = "S0" }
    properties = {
      allowProjectManagement = true
      customSubDomainName    = var.foundry_name
      publicNetworkAccess    = "Enabled"
      # No `restore = true`: restoring a soft-deleted account brings back stale
      # Agent Service state ("Project not found"). foundry_soft_delete_guard purges
      # any soft-deleted account with this name instead, so creation is always fresh.
      # Keys stay enabled: the free AI Search tier has no managed identity, so the
      # index vectorizer calls the embedding deployment with an account key.
      disableLocalAuth = false
    }
  }

  response_export_values = ["properties.endpoint"]

  # The guard is created before the account and destroyed after it, so its
  # destroy-time purge runs once the account is gone.
  depends_on = [terraform_data.foundry_soft_delete_guard]
}

# Purges a soft-deleted account with the same name (any resource group) before the
# account is created, and purges this account right after it is destroyed. Without
# this, `terraform destroy` / `azd down` leaves the name reserved for up to 48 hours,
# and recreating it means either failing or restoring the old, broken account.
# Its inputs come from variables only, so it does not depend on the account itself.
resource "terraform_data" "foundry_soft_delete_guard" {
  # Re-run the create-time check whenever the account name or location changes.
  triggers_replace = [var.subscription_id, var.location, var.foundry_name]

  input = {
    subscription_id = var.subscription_id
    location        = var.location
    name            = var.foundry_name
    script          = "${path.module}/scripts/foundry_guard.sh"
  }

  provisioner "local-exec" {
    command = "bash '${self.input.script}' purge-deleted '${self.input.subscription_id}' '${self.input.location}' '${self.input.name}' 0"
  }

  provisioner "local-exec" {
    when    = destroy
    command = "bash '${self.input.script}' purge-deleted '${self.input.subscription_id}' '${self.input.location}' '${self.input.name}' 180"
  }
}

resource "azapi_resource" "project" {
  type      = "Microsoft.CognitiveServices/accounts/projects@${local.foundry_api}"
  name      = var.project_name
  parent_id = azapi_resource.foundry.id
  location  = var.location
  tags      = merge(local.tags, { "true-name" = var.project_name })

  identity {
    type = "SystemAssigned"
  }

  body = {
    properties = {
      displayName = var.project_name
      description = "Foundry project for ${var.environment_name}"
    }
  }
}

# =====================================================================
# Model deployments. They are chained because the account accepts only
# one deployment operation at a time.
# =====================================================================
resource "azapi_resource" "chat_deployment" {
  type      = "Microsoft.CognitiveServices/accounts/deployments@${local.foundry_api}"
  name      = var.chat_model.deployment_name
  parent_id = azapi_resource.foundry.id

  body = {
    sku = { name = var.chat_model.sku, capacity = var.chat_model.capacity }
    properties = {
      model                = { format = "OpenAI", name = var.chat_model.name, version = var.chat_model.version }
      versionUpgradeOption = "OnceNewDefaultVersionAvailable"
    }
  }

  depends_on = [azapi_resource.project]
}

resource "azapi_resource" "judge_deployment" {
  type      = "Microsoft.CognitiveServices/accounts/deployments@${local.foundry_api}"
  name      = var.judge_model.deployment_name
  parent_id = azapi_resource.foundry.id

  body = {
    sku = { name = var.judge_model.sku, capacity = var.judge_model.capacity }
    properties = {
      model                = { format = "OpenAI", name = var.judge_model.name, version = var.judge_model.version }
      versionUpgradeOption = "OnceNewDefaultVersionAvailable"
    }
  }

  depends_on = [azapi_resource.chat_deployment]
}

resource "azapi_resource" "embedding_deployment" {
  type      = "Microsoft.CognitiveServices/accounts/deployments@${local.foundry_api}"
  name      = var.embedding_model.deployment_name
  parent_id = azapi_resource.foundry.id

  body = {
    sku = { name = var.embedding_model.sku, capacity = var.embedding_model.capacity }
    properties = {
      model                = { format = "OpenAI", name = var.embedding_model.name, version = var.embedding_model.version }
      versionUpgradeOption = "OnceNewDefaultVersionAvailable"
    }
  }

  depends_on = [azapi_resource.judge_deployment]
}

# =====================================================================
# Azure AI Search (Free tier: one per subscription, no SLA, 50 MB, 3 indexes)
# =====================================================================
resource "azurerm_search_service" "search" {
  name                = local.search_name
  resource_group_name = azurerm_resource_group.rg.name
  location            = azurerm_resource_group.rg.location
  sku                 = "free"

  # Accept both Entra ID (RBAC) and API keys; Foundry connects with Entra ID.
  local_authentication_enabled = true
  authentication_failure_mode  = "http401WithBearerChallenge"

  tags = merge(local.tags, { "true-name" = local.search_name })
}

# Project-level connection that Foundry tools and agents use to reach AI Search
resource "azapi_resource" "search_connection" {
  type      = "Microsoft.CognitiveServices/accounts/projects/connections@${local.foundry_api}"
  name      = local.search_connection_name
  parent_id = azapi_resource.project.id

  body = {
    properties = {
      category      = "CognitiveSearch"
      target        = local.search_endpoint
      authType      = "AAD"
      isSharedToAll = false
      metadata = {
        ApiType    = "Azure"
        ResourceId = azurerm_search_service.search.id
        location   = azurerm_search_service.search.location
      }
    }
  }
}

# =====================================================================
# Cosmos DB for NoSQL (Free tier: first 1000 RU/s + 25 GB, one per subscription)
# =====================================================================
resource "azurerm_cosmosdb_account" "cosmos" {
  name                = local.cosmos_name
  resource_group_name = azurerm_resource_group.rg.name
  location            = azurerm_resource_group.rg.location
  offer_type          = "Standard"
  kind                = "GlobalDocumentDB"
  free_tier_enabled   = true

  # Entra ID (RBAC) data-plane access only
  local_authentication_enabled = false

  consistency_policy {
    consistency_level = "Session"
  }

  geo_location {
    location          = azurerm_resource_group.rg.location
    failover_priority = 0
  }

  tags = merge(local.tags, { "true-name" = local.cosmos_name })
}

resource "azurerm_cosmosdb_sql_database" "db" {
  name                = var.cosmos_database_name
  resource_group_name = azurerm_resource_group.rg.name
  account_name        = azurerm_cosmosdb_account.cosmos.name
  throughput          = var.cosmos_throughput # shared across containers; stays within the free 1000 RU/s
}

# Agent chat history (agent-framework-azure-cosmos CosmosHistoryProvider).
# Created here because Entra-only data-plane RBAC cannot create containers.
resource "azurerm_cosmosdb_sql_container" "chat_history" {
  name                  = var.cosmos_chat_history_container
  resource_group_name   = azurerm_resource_group.rg.name
  account_name          = azurerm_cosmosdb_account.cosmos.name
  database_name         = azurerm_cosmosdb_sql_database.db.name
  partition_key_paths   = ["/session_id"]
  partition_key_version = 2
  default_ttl           = var.cosmos_chat_history_ttl_seconds
}

# SREBuddy (agents/10.srebuddy-rag-langgraph). They share the database's throughput.
# Partition keys can't be changed later without recreating the container.
resource "azurerm_cosmosdb_sql_container" "srebuddy_ingestion" {
  name                  = "srebuddy-ingestion"
  resource_group_name   = azurerm_resource_group.rg.name
  account_name          = azurerm_cosmosdb_account.cosmos.name
  database_name         = azurerm_cosmosdb_sql_database.db.name
  partition_key_paths   = ["/source_type"]
  partition_key_version = 2
  # No default_ttl: the ingestion state never expires
}

resource "azurerm_cosmosdb_sql_container" "srebuddy_conversations" {
  name                  = "srebuddy-conversations"
  resource_group_name   = azurerm_resource_group.rg.name
  account_name          = azurerm_cosmosdb_account.cosmos.name
  database_name         = azurerm_cosmosdb_sql_database.db.name
  partition_key_kind    = "MultiHash"
  partition_key_paths   = ["/user_id", "/conversation_id"]
  partition_key_version = 2
  default_ttl           = 2592000 # 30 days after the last change
}

resource "azurerm_cosmosdb_sql_container" "srebuddy_ratings" {
  name                  = "srebuddy-ratings"
  resource_group_name   = azurerm_resource_group.rg.name
  account_name          = azurerm_cosmosdb_account.cosmos.name
  database_name         = azurerm_cosmosdb_sql_database.db.name
  partition_key_paths   = ["/user_id"]
  partition_key_version = 2
  default_ttl           = 2592000 # 30 days after the last change
}

# AICA (agents/11.aica-langgraph). They share the database's throughput.
# Partition keys can't be changed later without recreating the container.
resource "azurerm_cosmosdb_sql_container" "aica_source" {
  name                  = "aica-source"
  resource_group_name   = azurerm_resource_group.rg.name
  account_name          = azurerm_cosmosdb_account.cosmos.name
  database_name         = azurerm_cosmosdb_sql_database.db.name
  partition_key_paths   = ["/bot"]
  partition_key_version = 2
  # No default_ttl: sample conversations stay until the loader replaces them
}

resource "azurerm_cosmosdb_sql_container" "aica_conversations" {
  name                  = "aica-conversations"
  resource_group_name   = azurerm_resource_group.rg.name
  account_name          = azurerm_cosmosdb_account.cosmos.name
  database_name         = azurerm_cosmosdb_sql_database.db.name
  partition_key_paths   = ["/conversation_key"]
  partition_key_version = 2
  default_ttl           = -1 # items expire only if they have their own ttl
}

resource "azurerm_cosmosdb_sql_container" "aica_runs" {
  name                  = "aica-runs"
  resource_group_name   = azurerm_resource_group.rg.name
  account_name          = azurerm_cosmosdb_account.cosmos.name
  database_name         = azurerm_cosmosdb_sql_database.db.name
  partition_key_paths   = ["/scope"]
  partition_key_version = 2
  default_ttl           = -1 # items expire only if they have their own ttl
}

resource "azurerm_cosmosdb_sql_container" "aica_reports" {
  name                  = "aica-reports"
  resource_group_name   = azurerm_resource_group.rg.name
  account_name          = azurerm_cosmosdb_account.cosmos.name
  database_name         = azurerm_cosmosdb_sql_database.db.name
  partition_key_paths   = ["/year"]
  partition_key_version = 2
  default_ttl           = -1 # items expire only if they have their own ttl
}

resource "azurerm_cosmosdb_sql_container" "aica_ratings" {
  name                  = "aica-ratings"
  resource_group_name   = azurerm_resource_group.rg.name
  account_name          = azurerm_cosmosdb_account.cosmos.name
  database_name         = azurerm_cosmosdb_sql_database.db.name
  partition_key_paths   = ["/user_id"]
  partition_key_version = 2
  default_ttl           = -1 # items expire only if they have their own ttl
}

# AppVitals (agents/12.appvitals-mcp-langgraph). They share the database's throughput.
# Partition keys can't be changed later without recreating the container.
resource "azurerm_cosmosdb_sql_container" "appvitals_snapshots" {
  name                  = "appvitals-snapshots"
  resource_group_name   = azurerm_resource_group.rg.name
  account_name          = azurerm_cosmosdb_account.cosmos.name
  database_name         = azurerm_cosmosdb_sql_database.db.name
  partition_key_paths   = ["/app_id"]
  partition_key_version = 2
  default_ttl           = -1 # items expire only if they have their own ttl
}

resource "azurerm_cosmosdb_sql_container" "appvitals_scores" {
  name                  = "appvitals-scores"
  resource_group_name   = azurerm_resource_group.rg.name
  account_name          = azurerm_cosmosdb_account.cosmos.name
  database_name         = azurerm_cosmosdb_sql_database.db.name
  partition_key_paths   = ["/app_id"]
  partition_key_version = 2
  default_ttl           = -1 # items expire only if they have their own ttl
}

resource "azurerm_cosmosdb_sql_container" "appvitals_reports" {
  name                  = "appvitals-reports"
  resource_group_name   = azurerm_resource_group.rg.name
  account_name          = azurerm_cosmosdb_account.cosmos.name
  database_name         = azurerm_cosmosdb_sql_database.db.name
  partition_key_paths   = ["/period"]
  partition_key_version = 2
  default_ttl           = -1 # items expire only if they have their own ttl
}

resource "azurerm_cosmosdb_sql_container" "appvitals_state" {
  name                  = "appvitals-state"
  resource_group_name   = azurerm_resource_group.rg.name
  account_name          = azurerm_cosmosdb_account.cosmos.name
  database_name         = azurerm_cosmosdb_sql_database.db.name
  partition_key_paths   = ["/scope"]
  partition_key_version = 2
  default_ttl           = -1 # items expire only if they have their own ttl
}

resource "azurerm_cosmosdb_sql_container" "appvitals_feedback" {
  name                  = "appvitals-feedback"
  resource_group_name   = azurerm_resource_group.rg.name
  account_name          = azurerm_cosmosdb_account.cosmos.name
  database_name         = azurerm_cosmosdb_sql_database.db.name
  partition_key_paths   = ["/user_id"]
  partition_key_version = 2
  default_ttl           = -1 # items expire only if they have their own ttl
}

# =====================================================================
# RBAC
# =====================================================================
locals {
  project_principal_id    = azapi_resource.project.identity[0].principal_id
  user_principal_id       = data.azurerm_client_config.current.object_id
  cosmos_data_contributor = "${azurerm_cosmosdb_account.cosmos.id}/sqlRoleDefinitions/00000000-0000-0000-0000-000000000002"
}

# Foundry project identity -> AI Search (the AI Search tool queries indexes as the project)
resource "azurerm_role_assignment" "project_search_index_reader" {
  scope                = azurerm_search_service.search.id
  role_definition_name = "Search Index Data Reader"
  principal_id         = local.project_principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_role_assignment" "project_search_service_contributor" {
  scope                = azurerm_search_service.search.id
  role_definition_name = "Search Service Contributor"
  principal_id         = local.project_principal_id
  principal_type       = "ServicePrincipal"
}

# Foundry project identity -> Cosmos DB data plane
resource "azurerm_cosmosdb_sql_role_assignment" "project_cosmos" {
  resource_group_name = azurerm_resource_group.rg.name
  account_name        = azurerm_cosmosdb_account.cosmos.name
  role_definition_id  = local.cosmos_data_contributor
  principal_id        = local.project_principal_id
  scope               = azurerm_cosmosdb_account.cosmos.id
}

# ---------------------------------------------------------------------
# Deploying user (the az login running azd). Subscription Owner already covers
# browsing and control-plane management; these add the data-plane rights Owner lacks.
# ---------------------------------------------------------------------

# Foundry Owner: full management of the account/projects plus all data actions
# (inference, agents, toolboxes, evaluations). Referenced by ID because Foundry
# role names have been renamed before ("Azure AI User" -> "Foundry User").
resource "azurerm_role_assignment" "user_foundry_owner" {
  scope              = azapi_resource.foundry.id
  role_definition_id = "/subscriptions/${var.subscription_id}/providers/Microsoft.Authorization/roleDefinitions/c883944f-8b7b-4483-af10-35834be79c4a"
  principal_id       = local.user_principal_id
}

resource "azurerm_role_assignment" "user_search_service_contributor" {
  scope                = azurerm_search_service.search.id
  role_definition_name = "Search Service Contributor"
  principal_id         = local.user_principal_id
}

resource "azurerm_role_assignment" "user_search_index_contributor" {
  scope                = azurerm_search_service.search.id
  role_definition_name = "Search Index Data Contributor"
  principal_id         = local.user_principal_id
}

resource "azurerm_cosmosdb_sql_role_assignment" "user_cosmos" {
  resource_group_name = azurerm_resource_group.rg.name
  account_name        = azurerm_cosmosdb_account.cosmos.name
  role_definition_id  = local.cosmos_data_contributor
  principal_id        = local.user_principal_id
  scope               = azurerm_cosmosdb_account.cosmos.id
}

# =====================================================================
# Readiness: fail the provision if the project's Agent Service never comes up,
# rather than discovering it later as "Project not found" in the agent scripts.
# Runs again whenever the account or project is replaced.
# =====================================================================
resource "terraform_data" "agent_service_ready" {
  triggers_replace = [azapi_resource.foundry.id, azapi_resource.project.id]

  provisioner "local-exec" {
    command = "bash '${path.module}/scripts/foundry_guard.sh' wait-agents '${local.project_endpoint}' 900"
  }

  depends_on = [
    azapi_resource.embedding_deployment,
    azurerm_role_assignment.user_foundry_owner,
  ]
}
