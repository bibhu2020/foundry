"""Everything that reads or writes Azure AI Search."""

import re
from dataclasses import asdict

from azure.core.exceptions import ResourceNotFoundError
from azure.search.documents.indexes.models import (
    HnswAlgorithmConfiguration,
    HnswParameters,
    SearchableField,
    SearchField,
    SearchIndex,
    SimpleField,
    VectorSearch,
    VectorSearchProfile,
)
from azure.search.documents.models import VectorizedQuery

from srebuddy.clients import embeddings, index_admin, search
from srebuddy.config import (
    AGENTICAI_APPS,
    EMBEDDING_DIMENSIONS,
    INDEX_NAME,
    MAX_CHUNKS,
    MAX_CHUNKS_PER_DOCUMENT,
    NEAREST_VECTORS,
    SOURCES,
)
from srebuddy.models import Chunk

# All fields of a chunk except the vector, which the index doesn't return
CHUNK_FIELDS = [
    "id",
    "document_id",
    "chunk_number",
    "source_type",
    "doc_type",
    "application",
    "title",
    "section",
    "content",
    "url",
    "document_date",
    "is_active",
    "is_generated",
]


# --- the index ---


def make_index() -> SearchIndex:
    """The index as DESIGN.md section 4 describes it."""
    fields = [
        SimpleField(name="id", type="Edm.String", key=True),
        SimpleField(name="document_id", type="Edm.String", filterable=True),
        SimpleField(name="source_type", type="Edm.String", filterable=True),
        SimpleField(name="application", type="Edm.String", filterable=True),
        SimpleField(name="chunk_number", type="Edm.Int32", filterable=True, sortable=True),
        SimpleField(name="is_active", type="Edm.Boolean", filterable=True),
        SimpleField(name="is_generated", type="Edm.Boolean"),
        SimpleField(name="doc_type", type="Edm.String"),
        SimpleField(name="url", type="Edm.String"),
        SimpleField(name="document_date", type="Edm.String"),
        SearchableField(name="title", analyzer_name="en.microsoft"),
        SearchableField(name="section", analyzer_name="en.microsoft"),
        SearchableField(name="content", analyzer_name="en.microsoft"),
        SearchField(
            name="content_vector",
            type="Collection(Edm.Single)",
            searchable=True,
            hidden=True,
            stored=False,
            vector_search_dimensions=EMBEDDING_DIMENSIONS,
            vector_search_profile_name="vectors",
        ),
    ]
    vector_search = VectorSearch(
        algorithms=[HnswAlgorithmConfiguration(name="hnsw", parameters=HnswParameters(metric="cosine"))],
        profiles=[VectorSearchProfile(name="vectors", algorithm_configuration_name="hnsw")],
    )
    return SearchIndex(name=INDEX_NAME, fields=fields, vector_search=vector_search)


def describe_fields(index: SearchIndex) -> dict[str, tuple]:
    """The settings of each field that must be the same for this code to work with the index."""
    settings = {}
    for field in index.fields:
        settings[field.name] = (
            field.type,
            bool(field.searchable),
            bool(field.filterable),
            field.analyzer_name,
            field.vector_search_dimensions,
        )
    return settings


async def ensure_index() -> None:
    """Create the index if it doesn't exist. Stops the program if it exists with other fields."""
    try:
        existing = await index_admin.get_index(INDEX_NAME)
    except ResourceNotFoundError:
        await index_admin.create_index(make_index())
        return
    if describe_fields(existing) != describe_fields(make_index()):
        raise SystemExit(f"The index {INDEX_NAME} has other fields: run with --rebuild-index")


async def delete_index() -> None:
    """Delete the index with everything in it, if it exists."""
    try:
        await index_admin.delete_index(INDEX_NAME)
    except ResourceNotFoundError:
        return


# --- writing ---


async def upload(chunks: list[Chunk]) -> None:
    """Add the chunks to the index, or replace those with the same ID."""
    for start in range(0, len(chunks), 100):
        batch = [asdict(chunk) for chunk in chunks[start : start + 100]]
        results = await search.merge_or_upload_documents(batch)
        if not all(result.succeeded for result in results):
            raise RuntimeError("Some chunks could not be uploaded")


async def delete_chunks(document_id: str, first: int, last: int) -> None:
    """Delete the chunks of a document from number `first` to number `last`."""
    keys = [{"id": f"{document_id}-{number}"} for number in range(first, last + 1)]
    if not keys:
        return
    results = await search.delete_documents(keys)
    if not all(result.succeeded for result in results):
        raise RuntimeError("Some chunks could not be deleted")


async def list_document_ids(source_type: str) -> dict[str, int]:
    """The highest chunk number of each document that the index holds for a source."""
    results = await search.search("*", filter=f"source_type eq '{source_type}'", select=["document_id", "chunk_number"])
    highest = {}
    async for entry in results:
        document_id = entry["document_id"]
        highest[document_id] = max(entry["chunk_number"], highest.get(document_id, 0))
    return highest


# --- searching ---


async def find_chunks(
    query: str,
    applications: list[str],
    exact_terms: list[str],
    include_inactive: bool,
    source_types: tuple[str, ...] = SOURCES,
) -> list[Chunk]:
    """The best chunks for a question, found by keywords and by meaning."""
    vector = await embeddings.aembed_query(query)
    results = await search.search(
        search_text=keywords(query, exact_terms),
        query_type="simple",
        search_mode="any",
        search_fields=["title", "section", "content"],
        vector_queries=[VectorizedQuery(vector=vector, k_nearest_neighbors=NEAREST_VECTORS, fields="content_vector")],
        filter=build_filter(applications, include_inactive, source_types),
        select=CHUNK_FIELDS,
        top=50,
    )

    best = []
    chunks_per_document = {}
    async for entry in results:
        chunk = to_chunk(entry)
        count = chunks_per_document.get(chunk.document_id, 0)
        if count == MAX_CHUNKS_PER_DOCUMENT:
            continue
        best.append(chunk)
        chunks_per_document[chunk.document_id] = count + 1
        if len(best) == MAX_CHUNKS:
            break
    return await add_next_chunks(best)


def keywords(query: str, exact_terms: list[str]) -> str:
    """The text for the keyword search, with the exact terms as phrases in double quotes."""
    # In the simple syntax these characters are operators: + | - " ( ) * ~ \
    parts = [re.sub(r'[+|\-"()*~\\]', " ", query)]
    for term in exact_terms:
        phrase = re.sub(r'["\\]', "", term)
        if phrase.strip():
            parts.append(f'"{phrase}"')
    return " ".join(parts)


def build_filter(applications: list[str], include_inactive: bool, source_types: tuple[str, ...]) -> str:
    """The filter for a search."""
    parts = [f"search.in(source_type, '{','.join(source_types)}', ',')"]
    if not include_inactive:
        parts.append("is_active eq true")
    if applications:
        names = [*applications, "All"]
        if any(name in AGENTICAI_APPS for name in applications):
            names.append("AgenticAI")
        # These can only be names from config.APPLICATIONS, so nothing needs escaping
        parts.append(f"search.in(application, '{','.join(names)}', ',')")
    return " and ".join(parts)


async def add_next_chunks(best: list[Chunk]) -> list[Chunk]:
    """Add the chunk after each of the first 3, because a procedure may continue there."""
    chunks = list(best)
    for chunk in best[:3]:
        next_chunk = await read_chunk(chunk.document_id, chunk.chunk_number + 1)
        if next_chunk and next_chunk.section == chunk.section and next_chunk not in chunks:
            chunks.append(next_chunk)

    # Documents in the order of their best chunk, and the chunks of one document in reading order
    document_ids = [chunk.document_id for chunk in best]
    return sorted(chunks, key=lambda chunk: (document_ids.index(chunk.document_id), chunk.chunk_number))


async def read_chunk(document_id: str, number: int) -> Chunk | None:
    """One chunk, or None if it doesn't exist."""
    try:
        entry = await search.get_document(f"{document_id}-{number}", selected_fields=CHUNK_FIELDS)
    except ResourceNotFoundError:
        return None
    return to_chunk(entry)


def to_chunk(entry: dict) -> Chunk:
    """An index entry as a Chunk."""
    values = {name: entry[name] for name in CHUNK_FIELDS}
    return Chunk(**values)
