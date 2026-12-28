"""The Azure clients, created once, and the one function that asks a model."""

from dataclasses import dataclass

import openai
from azure.cosmos.aio import CosmosClient
from azure.identity import DefaultAzureCredential
from azure.identity.aio import DefaultAzureCredential as AsyncDefaultAzureCredential
from langchain_azure_ai.chat_models import AzureAIOpenAIApiChatModel
from pydantic import BaseModel

from appvitals.config import (
    CHAT_MODEL,
    COSMOS_DATABASE,
    COSMOS_ENDPOINT,
    JUDGE_MODEL,
    PRICE_INPUT,
    PRICE_OUTPUT,
    PROJECT_ENDPOINT,
)

credential = DefaultAzureCredential()  # for the models
async_credential = AsyncDefaultAzureCredential()  # for Cosmos DB


def make_model(deployment: str, effort: str, retries: int, timeout: int) -> AzureAIOpenAIApiChatModel:
    """A model client. There is no temperature, because some GPT-5 models refuse it."""
    return AzureAIOpenAIApiChatModel(
        project_endpoint=PROJECT_ENDPOINT,
        credential=credential,
        model=deployment,
        reasoning_effort=effort,
        max_retries=retries,
        timeout=timeout,
        store=False,  # otherwise the service can keep a copy of each request, for longer than we may
    )


writer = make_model(CHAT_MODEL, "medium", 2, 120)
judge = make_model(JUDGE_MODEL, "medium", 8, 60)  # evaluation only

cosmos_client = CosmosClient(COSMOS_ENDPOINT, async_credential)
cosmos_db = cosmos_client.get_database_client(COSMOS_DATABASE)


async def close_all() -> None:
    """Close the asynchronous clients. Call this once, at the end of the program."""
    await cosmos_client.close()
    await async_credential.close()


@dataclass
class Usage:
    """What was used, to compute the cost."""

    input_tokens: int = 0
    output_tokens: int = 0


def add_usage(*usages: Usage) -> Usage:
    """The sum of several usages."""
    return Usage(
        input_tokens=sum(usage.input_tokens for usage in usages),
        output_tokens=sum(usage.output_tokens for usage in usages),
    )


def cost_of(usage: Usage) -> float:
    """The price in US dollars."""
    return (usage.input_tokens * PRICE_INPUT + usage.output_tokens * PRICE_OUTPUT) / 1_000_000


class UnusableAnswer(Exception):
    """The model didn't return the expected shape twice. Its cost still counts."""

    def __init__(self, usage: Usage):
        super().__init__("The model returned no usable answer")
        self.usage = usage


def is_refused(error: Exception) -> bool:
    """Whether the model's content filter refused the text. It would refuse it again each time."""
    return isinstance(error, openai.BadRequestError) and error.code == "content_filter"


async def ask(model, shape: type[BaseModel], system: str, human: str) -> tuple[BaseModel, Usage]:
    """Ask a model for an answer in a fixed shape. One more try if the shape is wrong."""
    runnable = model.with_structured_output(shape, include_raw=True)
    usage = Usage()
    for _ in range(2):
        reply = await runnable.ainvoke([("system", system), ("human", human)])
        used = reply["raw"].usage_metadata
        usage.input_tokens += used["input_tokens"]
        usage.output_tokens += used["output_tokens"]
        if reply["parsed"] is not None:
            return reply["parsed"], usage
    raise UnusableAnswer(usage)
