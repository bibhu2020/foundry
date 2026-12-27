"""The database in memory, for tests and evaluation."""

import copy
from collections.abc import AsyncIterator

from appvitals import store
from azure.cosmos.exceptions import (
    CosmosAccessConditionFailedError,
    CosmosResourceExistsError,
    CosmosResourceNotFoundError,
)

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


def latest_result(items: list[dict], day: str) -> list[dict]:
    found = [item for item in items if item["id"] <= day]
    return sorted(found, key=lambda item: item["id"], reverse=True)[:1]


def find_record(items: list[dict], source: str, record: str) -> list[dict]:
    found = []
    for item in items:
        if item["source"] == source and item["status"] == "used" and record in [row["id"] for row in item["records"]]:
            found.append(item)
    return sorted(found, key=lambda item: item["used_from"], reverse=True)[:1]


def results_between(items: list[dict], first: str, last: str) -> list[dict]:
    return [item for item in items if first <= item["id"] <= last]


QUERIES = {
    store.FIND_RECORD: find_record,
    store.RESULTS_BETWEEN: results_between,
    store.LATEST_SNAPSHOT: latest_snapshot,
    store.WAITING: waiting,
    store.LATEST_RESULT: latest_result,
    store.ALL_ITEMS: lambda items: items,
}


# --- containers ---


class MemoryContainer:
    """Behaves like a Cosmos DB container. Each write gives an item a new etag."""

    def __init__(self, partition_field: str):
        self.partition_field = partition_field
        self.items = {}  # by partition and ID
        self.partitions = {}  # the same items by partition, then by ID. Makes queries fast
        self.writes = 0

    async def upsert_item(self, item: dict) -> None:
        self.writes += 1
        place = (item[self.partition_field], item["id"])
        self.items[place] = {**copy.deepcopy(item), "_etag": str(self.writes)}
        self.partitions.setdefault(place[0], {})[place[1]] = self.items[place]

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
        del self.partitions[partition_key][item_id]

    async def query_items(
        self, query: str, parameters: list[dict], partition_key: str | None = None
    ) -> AsyncIterator[dict]:
        items = list(self.items.values())
        if partition_key is not None:
            items = list(self.partitions.get(partition_key, {}).values())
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
    for name, partition_field in store.PARTITION_KEYS.items():
        containers[name] = MemoryContainer(partition_field)
        setattr(store, name, containers[name])
    return containers
