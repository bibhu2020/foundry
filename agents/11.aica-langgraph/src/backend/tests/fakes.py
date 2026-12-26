"""Small stand-ins for Azure, which keep everything in memory."""

from types import SimpleNamespace

from azure.cosmos.exceptions import (
    CosmosAccessConditionFailedError,
    CosmosBatchOperationError,
    CosmosResourceExistsError,
    CosmosResourceNotFoundError,
)


class FakeContainer:
    """A Cosmos DB container. Each write gives an item a new etag."""

    def __init__(self, partition_field):
        self.partition_field = partition_field
        self.items = {}  # by partition and ID
        self.writes = 0
        self.before_batch = None  # called once before the next batch: someone else is faster

    async def upsert_item(self, item):
        self.writes += 1
        place = (item[self.partition_field], item["id"])
        self.items[place] = {**item, "_etag": str(self.writes)}

    async def create_item(self, item):
        if (item[self.partition_field], item["id"]) in self.items:
            raise CosmosResourceExistsError(status_code=409)
        await self.upsert_item(item)

    async def read_item(self, id, partition_key):
        if (partition_key, id) not in self.items:
            raise CosmosResourceNotFoundError(status_code=404)
        return dict(self.items[partition_key, id])

    async def replace_item(self, id, item, etag, match_condition):
        self.check_etag(item[self.partition_field], id, etag)
        await self.upsert_item(item)

    async def delete_item(self, id, partition_key, etag=None, match_condition=None):
        self.check_etag(partition_key, id, etag)
        del self.items[partition_key, id]

    async def execute_item_batch(self, operations, partition_key):
        """All operations or none."""
        if self.before_batch:
            faster, self.before_batch = self.before_batch, None
            await faster()
        before = dict(self.items)
        try:
            for name, values, *options in operations:
                if name == "create":
                    await self.create_item(*values)
                elif name == "upsert":
                    await self.upsert_item(*values)
                elif name == "replace":
                    await self.replace_item(*values, etag=options[0]["if_match_etag"], match_condition=None)
                else:
                    await self.delete_item(*values, partition_key=partition_key)
        except (CosmosResourceExistsError, CosmosResourceNotFoundError, CosmosAccessConditionFailedError) as error:
            self.items = before
            raise CosmosBatchOperationError(
                error_index=0, headers={}, status_code=error.status_code, message="", operation_responses=[]
            ) from error

    async def query_items(self, query, parameters=(), partition_key=None):
        """Understands only the conditions that our queries use."""
        values = {parameter["name"]: parameter["value"] for parameter in parameters}
        items = list(self.items.items())
        if "ORDER BY c.started_at DESC" in query:
            items = [(place, item) for place, item in items if "started_at" in item]
            items.sort(key=lambda found: found[1]["started_at"], reverse=True)
        for (partition, _), item in items:
            if partition_key and partition != partition_key:
                continue
            if "c.id = 'record'" in query and item["id"] != "record":
                continue
            if "@bot" in values and item["bot"] != values["@bot"]:
                continue
            if "@bots" in values and item["bot"] not in values["@bots"]:
                continue
            if "@weeks" in values and item["week"] not in values["@weeks"]:
                continue
            if "@statuses" in values and item["status"] not in values["@statuses"]:
                continue
            if "@since" in values and item["_ts"] < values["@since"]:
                continue
            if "@most_stars" in values and item["stars"] > values["@most_stars"]:
                continue
            if "@key" in values and values["@key"] not in item["conversation_keys"]:
                continue
            yield item["id"] if "SELECT VALUE c.id" in query else dict(item)

    def check_etag(self, partition, id, etag):
        if (partition, id) not in self.items:
            raise CosmosResourceNotFoundError(status_code=404)
        if etag and etag != self.items[partition, id]["_etag"]:
            raise CosmosAccessConditionFailedError(status_code=412)


class FakeLanguage:
    """Finds the texts it was told, and nothing else."""

    def __init__(self, found=None):
        self.found = found or {}  # text -> category, or (category, confidence)
        self.calls = []
        self.fails = False

    async def recognize_pii_entities(self, texts, language):
        self.calls.append(texts)
        return [self.answer(text) for text in texts]

    def answer(self, text):
        entities = []
        for wanted, category in self.found.items():
            category, confidence = category if isinstance(category, tuple) else (category, 0.9)
            offset = text.find(wanted)
            if offset >= 0:
                entities.append(
                    SimpleNamespace(
                        text=wanted, category=category, confidence_score=confidence, offset=offset, length=len(wanted)
                    )
                )
        return SimpleNamespace(is_error=self.fails, entities=entities)
