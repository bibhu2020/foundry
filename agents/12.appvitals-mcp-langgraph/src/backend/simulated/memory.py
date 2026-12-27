"""The database in memory, for tests and evaluation."""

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


class MemoryContainer:
    """Behaves like a Cosmos DB container. Each write gives an item a new etag."""

    def __init__(self, partition_field: str):
        self.partition_field = partition_field
        self.items = {}  # by partition and ID
        self.writes = 0

    async def upsert_item(self, item: dict) -> None:
        self.writes += 1
        place = (item[self.partition_field], item["id"])
        self.items[place] = {**item, "_etag": str(self.writes)}

    async def create_item(self, item: dict) -> None:
        if (item[self.partition_field], item["id"]) in self.items:
            raise CosmosResourceExistsError(status_code=409)
        await self.upsert_item(item)

    async def read_item(self, item_id: str, partition_key: str) -> dict:
        if (partition_key, item_id) not in self.items:
            raise CosmosResourceNotFoundError(status_code=404)
        return dict(self.items[partition_key, item_id])

    async def replace_item(self, item_id: str, item: dict, etag: str, match_condition) -> None:
        self.check_etag(item[self.partition_field], item_id, etag)
        await self.upsert_item(item)

    async def delete_item(
        self, item_id: str, partition_key: str, etag: str | None = None, match_condition=None
    ) -> None:
        self.check_etag(partition_key, item_id, etag)
        del self.items[partition_key, item_id]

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
