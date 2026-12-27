"""The database in memory, for tests and evaluation."""

import copy
from collections.abc import AsyncIterator

from appvitals import store
from azure.cosmos.exceptions import (
    CosmosAccessConditionFailedError,
    CosmosResourceExistsError,
    CosmosResourceNotFoundError,
)

PARTITION_KEYS = {
    "snapshots": "app_id",
    "scores": "app_id",
    "reports": "period",
    "state": "scope",
    "feedback": "user_id",
}


# --- the queries of store.py. Each function does the same as the query ---


def latest_snapshot(items: list[dict], source: str, moment: str) -> list[dict]:
    found = []
    for item in items:
        if item["source"] == source and item["status"] == "used" and item["used_from"] <= moment:
            found.append(item)
    found.sort(key=lambda item: item["used_from"], reverse=True)
    return found[:1]


def waiting(items: list[dict], collection: str) -> list[dict]:
    return [item for item in items if item["collection"] == collection and item["status"] == "waiting"]


QUERIES = {store.LATEST_SNAPSHOT: latest_snapshot, store.WAITING: waiting}


# --- containers ---


class MemoryContainer:
    """Behaves like a Cosmos DB container. Each write gives an item a new etag."""

    def __init__(self, partition_field: str):
        self.partition_field = partition_field
        self.items = {}  # by partition and ID
        self.writes = 0

    async def upsert_item(self, item: dict) -> None:
        self.writes += 1
        place = (item[self.partition_field], item["id"])
        self.items[place] = {**copy.deepcopy(item), "_etag": str(self.writes)}

    async def create_item(self, item: dict) -> None:
        if (item[self.partition_field], item["id"]) in self.items:
            raise CosmosResourceExistsError(status_code=409)
        await self.upsert_item(item)

    async def read_item(self, item_id: str, partition_key: str) -> dict:
        if (partition_key, item_id) not in self.items:
            raise CosmosResourceNotFoundError(status_code=404)
        return copy.deepcopy(self.items[partition_key, item_id])

    async def replace_item(self, item_id: str, item: dict, etag: str, match_condition) -> None:
        self.check_etag(item[self.partition_field], item_id, etag)
        await self.upsert_item(item)

    async def delete_item(
        self, item_id: str, partition_key: str, etag: str | None = None, match_condition=None
    ) -> None:
        self.check_etag(partition_key, item_id, etag)
        del self.items[partition_key, item_id]

    async def query_items(
        self, query: str, parameters: list[dict], partition_key: str | None = None
    ) -> AsyncIterator[dict]:
        items = []
        for (partition, _), item in self.items.items():
            if partition_key is None or partition == partition_key:
                items.append(item)
        values = {parameter["name"].removeprefix("@"): parameter["value"] for parameter in parameters}
        for item in QUERIES[query](items, **values):  # an unknown query is an error
            yield copy.deepcopy(item)

    def check_etag(self, partition_key: str, item_id: str, etag: str | None) -> None:
        if (partition_key, item_id) not in self.items:
            raise CosmosResourceNotFoundError(status_code=404)
        if etag and etag != self.items[partition_key, item_id]["_etag"]:
            raise CosmosAccessConditionFailedError(status_code=412)


def use_memory() -> dict[str, MemoryContainer]:
    """Replace the five containers of the store with empty ones in memory."""
    containers = {}
    for name, partition_field in PARTITION_KEYS.items():
        containers[name] = MemoryContainer(partition_field)
        setattr(store, name, containers[name])
    return containers
