"""The fixed lists and the sample pages in data/."""

import json

from aica.config import DATA_DIR


def read_list(name: str):
    """One file of data/catalog/."""
    return json.loads((DATA_DIR / "catalog" / name).read_text(encoding="utf-8"))


INTENTS = read_list("intents.json")
PRODUCTS = read_list("products.json")
NAMES = read_list("known_names.json")
INTENT_IDS = tuple(intent["id"] for intent in INTENTS)
PRODUCT_IDS = tuple(product["id"] for product in PRODUCTS)
PRODUCT_NAMES = {product["id"]: product["name"] for product in PRODUCTS}
COMPETITORS = tuple(NAMES["competitors"])


def make_known_names() -> frozenset[str]:
    """Names in lower case that aren't personal data, and words that Azure Language takes for names by mistake."""
    names = (
        NAMES["vendors"]
        + NAMES["competitors"]
        + NAMES["competitor_products"]
        + NAMES["assistants"]
        + NAMES["not_names"]
    )
    for product in PRODUCTS:
        names = names + [product["name"], *product["aliases"]]
    return frozenset(name.lower() for name in names)


def read_pages() -> dict[str, str]:
    """The text of each sample page, by the address in its first line."""
    pages = {}
    for file in sorted((DATA_DIR / "pages").glob("*.md")):
        first_line, text = file.read_text(encoding="utf-8").split("\n", 1)
        pages[first_line.removeprefix("url:").strip()] = text.strip()
    return pages


KNOWN_NAMES = make_known_names()
PAGES = read_pages()


def load_page(url: str) -> str | None:
    """The text of a cited page, or None if we don't have it."""
    return PAGES.get(url)
