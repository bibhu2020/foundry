# azd writes these into .azure/<env>/.env. Names must be UPPER_SNAKE_CASE.
output "AZURE_LOCATION" {
  value = azurerm_resource_group.rg.location
}

output "AZURE_RESOURCE_GROUP" {
  value = azurerm_resource_group.rg.name
}

# ---------- Foundry ----------
output "AZURE_AI_ACCOUNT_NAME" {
  value = azapi_resource.foundry.name
}

output "AZURE_AI_PROJECT_NAME" {
  value = azapi_resource.project.name
}

output "AZURE_AI_PROJECT_ENDPOINT" {
  value = local.project_endpoint
}

output "AZURE_OPENAI_ENDPOINT" {
  value = local.openai_endpoint
}

output "AZURE_AI_CHAT_DEPLOYMENT" {
  value = azapi_resource.chat_deployment.name
}

output "AZURE_AI_JUDGE_DEPLOYMENT" {
  value = azapi_resource.judge_deployment.name
}

output "AZURE_AI_EMBEDDING_DEPLOYMENT" {
  value = azapi_resource.embedding_deployment.name
}

output "AZURE_AI_EMBEDDING_MODEL" {
  value = var.embedding_model.name
}

output "AZURE_AI_EMBEDDING_DIMENSIONS" {
  value = tostring(var.embedding_model.dimensions)
}

# ---------- AI Search ----------
output "AZURE_SEARCH_SERVICE_NAME" {
  value = azurerm_search_service.search.name
}

output "AZURE_SEARCH_ENDPOINT" {
  value = local.search_endpoint
}

output "AZURE_SEARCH_CONNECTION_NAME" {
  value = azapi_resource.search_connection.name
}

output "AZURE_SEARCH_INDEX_NAME" {
  value = var.search_index_name
}

output "AZURE_AI_TOOLBOX_NAME" {
  value = var.toolbox_name
}

# ---------- Cosmos DB ----------
output "AZURE_COSMOS_ACCOUNT_NAME" {
  value = azurerm_cosmosdb_account.cosmos.name
}

output "AZURE_COSMOS_ENDPOINT" {
  value = azurerm_cosmosdb_account.cosmos.endpoint
}

output "AZURE_COSMOS_DATABASE" {
  value = azurerm_cosmosdb_sql_database.db.name
}

output "AZURE_COSMOS_CHAT_HISTORY_CONTAINER" {
  value = azurerm_cosmosdb_sql_container.chat_history.name
}
