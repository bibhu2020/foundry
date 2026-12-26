"""The Azure clients, created once, and the one function that asks a model."""

from dataclasses import dataclass

import openai
from azure.ai.textanalytics.aio import TextAnalyticsClient
from azure.cosmos.aio import CosmosClient
from azure.identity import DefaultAzureCredential
from azure.identity.aio import DefaultAzureCredential as AsyncDefaultAzureCredential
from langchain_azure_ai.chat_models import AzureAIOpenAIApiChatModel
from pydantic import BaseModel

from aica.config import (
    CHAT_MODEL,
    COSMOS_DATABASE,
    COSMOS_ENDPOINT,
    JUDGE_MODEL,
    LANGUAGE_ENDPOINT,
    PRICE_INPUT,
    PRICE_LANGUAGE,
    PRICE_OUTPUT,
    PROJECT_ENDPOINT,
)

credential = DefaultAzureCredential()  # for the models
async_credential = AsyncDefaultAzureCredential()  # for Azure Language and Cosmos DB


def make_model(deployment: str, effort: str, retries: int, timeout: int) -> AzureAIOpenAIApiChatModel:
    """A model client. There is no temperature, because some GPT-5 models refuse it."""
    return AzureAIOpenAIApiChatModel(
        project_endpoint=PROJECT_ENDPOINT,
        credential=credential,
        model=deployment,
        reasoning_effort=effort,
        max_retries=retries,
        timeout=timeout,
        store=False,  # otherwise the service can keep a copy of each request, outside our 90 days
    )


labeler = make_model(CHAT_MODEL, "low", 6, 60)  # the analysis can wait for the model limit
writer = make_model(CHAT_MODEL, "medium", 2, 60)  # reports
chat = make_model(CHAT_MODEL, "low", 2, 30)  # a person is waiting
judge = make_model(JUDGE_MODEL, "medium", 8, 60)  # evaluation only

language = TextAnalyticsClient(LANGUAGE_ENDPOINT, async_credential)
cosmos_client = CosmosClient(COSMOS_ENDPOINT, async_credential)
cosmos_db = cosmos_client.get_database_client(COSMOS_DATABASE)


async def close_all() -> None:
    """Close the asynchronous clients. Call this once, at the end of the program."""
    await language.close()
    await cosmos_client.close()
    await async_credential.close()


@dataclass
class Usage:
    """What was used, to compute the cost."""

    input_tokens: int = 0
    output_tokens: int = 0
    language_records: int = 0


def add_usage(*usages: Usage) -> Usage:
    """The sum of several usages."""
    return Usage(
        input_tokens=sum(usage.input_tokens for usage in usages),
        output_tokens=sum(usage.output_tokens for usage in usages),
        language_records=sum(usage.language_records for usage in usages),
    )


def cost_of(usage: Usage) -> float:
    """The price in US dollars."""
    model_cost = (usage.input_tokens * PRICE_INPUT + usage.output_tokens * PRICE_OUTPUT) / 1_000_000
    return model_cost + usage.language_records * PRICE_LANGUAGE / 1_000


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
