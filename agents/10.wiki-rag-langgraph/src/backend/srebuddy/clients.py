"""The Azure clients. They are created once, here, and imported where needed."""

from azure.cosmos.aio import CosmosClient
from azure.identity import DefaultAzureCredential, get_bearer_token_provider
from azure.identity.aio import DefaultAzureCredential as AsyncDefaultAzureCredential
from azure.search.documents.aio import SearchClient
from azure.search.documents.indexes.aio import SearchIndexClient
from langchain_azure_ai.chat_models import AzureAIOpenAIApiChatModel
from langchain_openai import AzureOpenAIEmbeddings

from srebuddy.config import (
    CHAT_MODEL,
    COSMOS_DATABASE,
    COSMOS_ENDPOINT,
    EMBEDDING_DIMENSIONS,
    EMBEDDING_MODEL,
    INDEX_NAME,
    JUDGE_MODEL,
    OPENAI_ENDPOINT,
    PROJECT_ENDPOINT,
    SEARCH_ENDPOINT,
)

credential = DefaultAzureCredential()  # for the models
async_credential = AsyncDefaultAzureCredential()  # for Cosmos DB and Search

# store=False: otherwise the Responses API can keep a copy of each question in Foundry, outside our 30 days.
# There is no temperature, because some GPT-5 models refuse it.
chat = AzureAIOpenAIApiChatModel(
    project_endpoint=PROJECT_ENDPOINT,
    credential=credential,
    model=CHAT_MODEL,
    max_retries=2,
    timeout=30,
    store=False,
    reasoning_effort="low",  # understands follow-up questions better, for about half a second more
)
answer_chat = AzureAIOpenAIApiChatModel(
    project_endpoint=PROJECT_ENDPOINT,
    credential=credential,
    model=CHAT_MODEL,
    max_retries=2,
    timeout=30,
    store=False,
    reasoning_effort="medium",  # leaves out fewer steps and warnings
)
image_chat = AzureAIOpenAIApiChatModel(
    project_endpoint=PROJECT_ENDPOINT,
    credential=credential,
    model=CHAT_MODEL,
    max_retries=2,
    timeout=60,
    store=False,
    reasoning_effort="medium",  # with "low" it sometimes reads an arrow in a diagram the wrong way
)
judge = AzureAIOpenAIApiChatModel(
    project_endpoint=PROJECT_ENDPOINT,
    credential=credential,
    model=JUDGE_MODEL,
    max_retries=8,  # its limit of tokens per minute is low, and the evaluation can wait
    timeout=60,
    store=False,
)

# This needs the account endpoint. The project endpoint answers 404 for embeddings.
embeddings = AzureOpenAIEmbeddings(
    azure_endpoint=OPENAI_ENDPOINT,
    azure_deployment=EMBEDDING_MODEL,
    api_version="2024-10-21",
    dimensions=EMBEDDING_DIMENSIONS,
    max_retries=6,
    azure_ad_token_provider=get_bearer_token_provider(credential, "https://cognitiveservices.azure.com/.default"),
)

search = SearchClient(SEARCH_ENDPOINT, INDEX_NAME, async_credential)
index_admin = SearchIndexClient(SEARCH_ENDPOINT, async_credential)
cosmos_client = CosmosClient(COSMOS_ENDPOINT, async_credential)
cosmos_db = cosmos_client.get_database_client(COSMOS_DATABASE)


async def close_all() -> None:
    """Close the asynchronous clients. Call this once, at the end of the program."""
    await search.close()
    await index_admin.close()
    await cosmos_client.close()
    await async_credential.close()
