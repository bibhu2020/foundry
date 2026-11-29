variable "environment_name" {
  description = "azd environment name (AZURE_ENV_NAME). Used for naming and tagging."
  type        = string
  validation {
    condition     = length(var.environment_name) >= 1 && length(var.environment_name) <= 40
    error_message = "environment_name must be 1-40 characters."
  }
}

variable "location" {
  description = "Azure region (AZURE_LOCATION). Every model below must be available there."
  type        = string
}

variable "subscription_id" {
  description = "Target subscription (AZURE_SUBSCRIPTION_ID)."
  type        = string
}

# ---------- Foundry ----------
variable "foundry_name" {
  description = "Foundry (AIServices) account name. It is also the custom subdomain, so it must be globally unique."
  type        = string
  default     = "bpmfoundry"
}

variable "project_name" {
  description = "Foundry project name."
  type        = string
  default     = "bpmproject1"
}

variable "chat_model" {
  description = "Primary GPT deployment used by agents."
  type = object({
    deployment_name = string
    name            = string
    version         = string
    sku             = string
    capacity        = number # thousands of tokens per minute
  })
  default = {
    deployment_name = "gpt-5.4-mini"
    name            = "gpt-5.4-mini"
    version         = "2026-03-17"
    sku             = "GlobalStandard"
    capacity        = 200
  }
}

variable "judge_model" {
  description = "Model used as the LLM judge by Foundry evaluators."
  type = object({
    deployment_name = string
    name            = string
    version         = string
    sku             = string
    capacity        = number
  })
  default = {
    deployment_name = "judge-gpt-5.4"
    name            = "gpt-5.4"
    version         = "2026-03-05"
    sku             = "GlobalStandard"
    capacity        = 50
  }
}

variable "embedding_model" {
  description = "Embedding model used to vectorize content for AI Search."
  type = object({
    deployment_name = string
    name            = string
    version         = string
    sku             = string
    capacity        = number
    dimensions      = number
  })
  default = {
    deployment_name = "text-embedding-3-large"
    name            = "text-embedding-3-large"
    version         = "1"
    sku             = "GlobalStandard"
    capacity        = 50
    dimensions      = 3072
  }
}

# ---------- AI Search ----------
variable "search_index_name" {
  description = "Index the post-provision hook creates; the toolbox tool points at it."
  type        = string
  default     = "bpm-docs"
}

variable "toolbox_name" {
  description = "Foundry toolbox (project-level tool collection) that exposes the AI Search index."
  type        = string
  default     = "bpm-search-tools"
}

# ---------- Cosmos DB ----------
variable "cosmos_database_name" {
  description = "Cosmos DB SQL database name."
  type        = string
  default     = "bpmdb"
}

variable "cosmos_chat_history_container" {
  description = "Cosmos DB container that stores agent conversation history."
  type        = string
  default     = "chat-history"
}

variable "cosmos_chat_history_ttl_seconds" {
  description = "Auto-delete chat history messages after this many seconds (-1 = keep forever)."
  type        = number
  default     = 7776000 # 90 days
}

variable "cosmos_throughput" {
  description = "Shared database RU/s. Free tier covers the first 1000 RU/s per subscription."
  type        = number
  default     = 1000
}
