"""Tests for describing images."""

import asyncio
import io

import pytest
from langchain_core.messages import AIMessage
from PIL import Image
from srebuddy import store
from srebuddy.ingest import images

from tests.fakes import FakeContainer
from tests.test_pipeline import made_up_token


class FakeChat:
    """The chat model, which always gives the same reply."""

    def __init__(self, reply: str):
        self.reply = reply
        self.calls = []

    async def ainvoke(self, messages):
        self.calls.append(messages)
        return AIMessage(self.reply)


@pytest.fixture
def container(monkeypatch):
    container = FakeContainer()
    monkeypatch.setattr(store, "ingestion", container)
    return container


def make_image(color: str, format: str = "PNG") -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (10, 10), color).save(output, format=format)
    return output.getvalue()


def use_reply(monkeypatch, reply: str) -> FakeChat:
    chat = FakeChat(reply)
    monkeypatch.setattr(images, "image_chat", chat)
    return chat


def test_each_distinct_image_is_described_once(monkeypatch, container):
    chat = use_reply(monkeypatch, "A diagram.")
    for color in ("red", "red", "blue"):
        assert asyncio.run(images.describe(make_image(color))) == "A diagram."
    assert len(chat.calls) == 2


def test_a_changed_prompt_describes_the_image_again(monkeypatch, container):
    chat = use_reply(monkeypatch, "A diagram.")
    asyncio.run(images.describe(make_image("red")))
    monkeypatch.setattr(images, "IMAGE_PROMPT", "Another prompt")
    asyncio.run(images.describe(make_image("red")))
    assert len(chat.calls) == 2


@pytest.mark.parametrize("format", ["PNG", "JPEG"])
def test_the_model_gets_the_image_with_its_type(monkeypatch, container, format):
    chat = use_reply(monkeypatch, "A diagram.")
    asyncio.run(images.describe(make_image("red", format)))
    url = chat.calls[0][1].content[0]["image_url"]["url"]
    assert url.startswith(f"data:image/{format.lower()};base64,")


def test_a_description_with_a_secret_is_not_saved(monkeypatch, container):
    reply = f"It shows {made_up_token()}"
    use_reply(monkeypatch, reply)
    assert asyncio.run(images.describe(make_image("red"))) == reply  # ingestion scans it and blocks the document
    assert container.items == {}


def test_an_empty_description_is_an_error(monkeypatch, container):
    use_reply(monkeypatch, " ")
    with pytest.raises(ValueError, match="no description"):
        asyncio.run(images.describe(make_image("red")))
    assert container.items == {}
