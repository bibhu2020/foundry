"""Small stand-ins for Azure, which keep everything in memory."""

from azure.cosmos.exceptions import (
    CosmosAccessConditionFailedError,
    CosmosResourceExistsError,
    CosmosResourceNotFoundError,
)


class FakeContainer:
    """The Cosmos DB container of the ingestion state. Each write gives an item a new etag."""

    def __init__(self):
        self.items = {}  # by ID; the tests use one source only
        self.writes = 0

    async def upsert_item(self, item):
        self.writes += 1
        self.items[item["id"]] = {**item, "_etag": str(self.writes)}

    async def create_item(self, item):
        if item["id"] in self.items:
            raise CosmosResourceExistsError
        await self.upsert_item(item)

    async def read_item(self, id, partition_key):
        if id not in self.items:
            raise CosmosResourceNotFoundError
        return dict(self.items[id])

    async def replace_item(self, id, item, etag, match_condition):
        self.check_etag(id, etag)
        await self.upsert_item(item)

    async def delete_item(self, id, partition_key, etag=None, match_condition=None):
        self.check_etag(id, etag)
        del self.items[id]

    async def query_items(self, query, parameters, partition_key):
        for id, item in self.items.items():
            if id.startswith("doc-"):
                yield dict(item)

    def check_etag(self, id, etag):
        if id not in self.items:
            raise CosmosResourceNotFoundError
        if etag and etag != self.items[id]["_etag"]:
            raise CosmosAccessConditionFailedError


class FakeIndex:
    """The search index and the embedding model."""

    def __init__(self):
        self.chunks = {}  # by ID
        self.embedded = 0  # how many texts were embedded
        self.is_down = False

    async def ensure_index(self):
        pass

    async def aembed_documents(self, texts):
        if self.is_down:
            raise TimeoutError("no answer")
        self.embedded += len(texts)
        return [[0.0] for _ in texts]

    async def upload(self, chunks):
        for chunk in chunks:
            self.chunks[chunk.id] = chunk

    async def delete_chunks(self, document_id, first, last):
        for number in range(first, last + 1):
            self.chunks.pop(f"{document_id}-{number}", None)

    async def list_document_ids(self, source_type):
        return {chunk.document_id: 0 for chunk in self.chunks.values()}

    def all_text(self):
        return "\n".join(chunk.content for chunk in self.chunks.values())
