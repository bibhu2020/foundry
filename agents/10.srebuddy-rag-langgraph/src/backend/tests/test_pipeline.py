"""Tests for an ingestion run. Each test starts with a folder of 9 short documents."""

import asyncio
import random
import string
from datetime import timedelta

import pytest
from srebuddy import search_index, store
from srebuddy.ingest import pipeline
from srebuddy.ingest.__main__ import approve

from tests.fakes import FakeContainer, FakeIndex


@pytest.fixture
def folder(tmp_path):
    for number in range(9):
        (tmp_path / f"page{number}.md").write_text(f"text {number}")
    return tmp_path


@pytest.fixture
def container(monkeypatch):
    container = FakeContainer()
    monkeypatch.setattr(store, "ingestion", container)
    monkeypatch.setattr(store, "local_user_id", lambda: "me")
    return container


@pytest.fixture
def index(monkeypatch):
    index = FakeIndex()
    monkeypatch.setattr(pipeline, "embeddings", index)
    monkeypatch.setattr(search_index, "ensure_index", index.ensure_index)
    monkeypatch.setattr(search_index, "upload", index.upload)
    monkeypatch.setattr(search_index, "delete_chunks", index.delete_chunks)
    monkeypatch.setattr(search_index, "list_document_ids", index.list_document_ids)
    return index


def run(folder, **options) -> pipeline.Report:
    return asyncio.run(pipeline.run("wiki", folder, **options))


def read_state(path: str) -> dict:
    return asyncio.run(store.list_documents("wiki"))[path]


def made_up_token() -> str:
    return "ghp_" + "".join(random.choices(string.ascii_letters + string.digits, k=36))


def test_new_documents_are_added(folder, container, index):
    report = run(folder)
    assert len(report.added) == 9
    assert len(index.chunks) == 9
    assert read_state("page1.md")["state"] == "indexed"
    assert asyncio.run(store.read_checkpoint("wiki"))["finished_at"]
    assert "lock" not in container.items


def test_unchanged_documents_are_not_embedded_again(folder, container, index):
    run(folder)
    report = run(folder)
    assert len(report.unchanged) == 9
    assert report.added == report.changed == []
    assert index.embedded == 9


def test_a_shorter_version_leaves_nothing_behind(folder, container, index):
    paragraphs = [f"Paragraph {number}. " + "The gateway is down. " * 20 for number in range(20)]
    (folder / "page0.md").write_text("\n\n".join(paragraphs))
    run(folder)
    assert read_state("page0.md")["chunk_count"] > 2

    (folder / "page0.md").write_text("short now")
    report = run(folder)
    assert report.changed == ["page0.md"]
    assert read_state("page0.md")["chunk_count"] == 1
    assert len(index.chunks) == 9
    assert "short now" in index.all_text()
    assert "Paragraph" not in index.all_text()


def test_a_deleted_document_disappears(folder, container, index):
    run(folder)
    (folder / "page3.md").unlink()
    report = run(folder)
    assert report.deleted == ["page3.md"]
    assert "text 3" not in index.all_text()
    assert len(asyncio.run(store.list_documents("wiki"))) == 8


def test_more_than_20_percent_deletions_need_confirmation(folder, container, index):
    run(folder)
    (folder / "page0.md").unlink()
    (folder / "page1.md").unlink()
    (folder / "page5.md").write_text("changed")
    with pytest.raises(pipeline.RunStopped, match="page0.md") as stopped:
        run(folder)
    assert "--confirm-deletions" in str(stopped.value)
    assert len(index.chunks) == 9
    assert "changed" not in index.all_text()
    assert "lock" not in container.items

    report = run(folder, confirm_deletions=True)
    assert report.deleted == ["page0.md", "page1.md"]


def test_renamed_documents_do_not_count_as_deletions(folder, container, index):
    run(folder)
    for number in range(5):
        (folder / f"page{number}.md").rename(folder / f"moved{number}.md")
    report = run(folder)
    assert len(report.added) == 5
    assert len(report.deleted) == 5
    urls = [chunk.url for chunk in index.chunks.values()]
    assert len(urls) == 9
    assert "/api/documents/wiki/moved0.md" in urls
    assert "/api/documents/wiki/page0.md" not in urls


def test_a_failed_document_keeps_its_older_version_and_is_tried_again(folder, container, index):
    run(folder)
    (folder / "page0.md").write_text("new text")
    index.is_down = True
    report = run(folder)
    assert report.failed == ["page0.md (TimeoutError: no answer)"]
    assert read_state("page0.md")["state"] == "failed"
    assert "text 0" in index.all_text()

    index.is_down = False
    assert run(folder).changed == ["page0.md"]
    assert "new text" in index.all_text()


def test_a_failed_document_is_tried_again_even_if_its_file_is_as_before(folder, container, index):
    run(folder)
    (folder / "page0.md").write_text("new text")
    index.is_down = True
    run(folder)

    index.is_down = False
    (folder / "page0.md").write_text("text 0")
    assert run(folder).changed == ["page0.md"]
    assert read_state("page0.md")["state"] == "indexed"


def test_one_bad_document_does_not_stop_the_others(folder, container, index):
    (folder / "bad.md").write_text("---\ntitle: [\n---\ntext")
    report = run(folder)
    assert len(report.added) == 9
    assert len(report.failed) == 1


def test_a_document_with_a_secret_is_blocked_and_its_older_version_removed(folder, container, index):
    run(folder)
    token = made_up_token()
    (folder / "page0.md").write_text(f"token {token}")
    report = run(folder)
    assert report.blocked == ["page0.md (GitHub token)"]
    assert len(index.chunks) == 8
    assert token not in str(container.items)
    assert run(folder).blocked == ["page0.md (GitHub token)"]  # listed again in every run


def test_an_approval_ends_when_the_document_changes(folder, container, index):
    token = made_up_token()
    (folder / "page0.md").write_text(f"token {token}")
    run(folder)
    assert asyncio.run(approve("wiki", "page0.md")) == 0
    assert read_state("page0.md")["approval"]["by"] == "me"
    assert run(folder).blocked == []
    assert token in index.all_text()

    (folder / "page0.md").write_text(f"changed {token}")
    assert run(folder).blocked == ["page0.md (GitHub token)"]


def test_only_a_blocked_document_can_be_approved(folder, container, index):
    run(folder)
    assert asyncio.run(approve("wiki", "page0.md")) == 1
    assert asyncio.run(approve("wiki", "unknown.md")) == 1


def test_an_empty_source_changes_nothing(folder, container, index):
    run(folder)
    for file in folder.iterdir():
        file.unlink()
    with pytest.raises(pipeline.RunStopped, match="The source is empty"):
        run(folder, confirm_deletions=True)
    assert len(index.chunks) == 9


def test_a_rebuild_loads_everything_and_removes_unknown_documents(folder, container, index):
    run(folder)
    container.items.pop(read_state("page0.md")["id"])  # its state is lost,
    (folder / "page0.md").unlink()  # and so is its file
    report = run(folder, rebuild=True)
    assert len(report.changed) == 8
    assert index.embedded == 9 + 8
    assert len(index.chunks) == 8
    assert "text 0" not in index.all_text()


def test_an_active_run_blocks_another_one(folder, container, index):
    asyncio.run(store.take_lock("wiki", "someone else"))
    with pytest.raises(store.RunActive):
        run(folder)
    assert index.chunks == {}
    assert container.items["lock"]["run_id"] == "someone else"


def test_an_expired_lock_is_taken_over(folder, container, index):
    asyncio.run(store.take_lock("wiki", "crashed"))
    container.items["lock"]["expires_at"] = (store.now() - timedelta(minutes=1)).isoformat()
    assert len(run(folder).added) == 9


def test_a_run_that_loses_its_lock_stops_at_once(folder, container, index, monkeypatch):
    async def lose_lock(chunks):
        container.items["lock"]["run_id"] = "someone else"

    monkeypatch.setattr(search_index, "upload", lose_lock)
    with pytest.raises(store.RunActive):
        run(folder)
    assert len(asyncio.run(store.list_documents("wiki"))) == 1  # only the first document
    assert container.items["lock"]["run_id"] == "someone else"
