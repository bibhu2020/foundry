"""Made-up chunks, sources and drafts for the tests."""

from srebuddy.models import Chunk, Source
from srebuddy.workflow.prompts import AnswerDraft, Statement, Step

RESTART_PAGE = """Restart a Space (All)
Steps

1. Check that `HF_TOKEN` is set, then look for `Circuit is OPEN` in the log.
2. Select **Restart this Space**, and **never run kubectl delete all**.

```bash
rm -rf /tmp/cache
  curl -X POST https://example.com/restart
```

| Setting | Value |
|---|---|
| Restart command | kubectl rollout restart |"""


def make_chunk(name: str, content: str = RESTART_PAGE, is_active: bool = True, is_generated: bool = False) -> Chunk:
    return Chunk(
        id=f"{name}-0",
        document_id=name,
        chunk_number=0,
        source_type="wiki",
        doc_type="SOP",
        application="All",
        title=f"Title of {name}",
        section="Steps",
        content=content,
        url=f"/api/documents/wiki/{name}.md",
        document_date="2026-01-02",
        is_active=is_active,
        is_generated=is_generated,
    )


def make_source(number: int, name: str, is_active: bool = True) -> Source:
    return Source(number, f"Title of {name}", f"/api/documents/wiki/{name}.md", "wiki", "2026-01-02", is_active)


def make_statement(text: str, citations: list[int]) -> Statement:
    return Statement(text=text, citations=citations)


def make_step(code: str, citations: list[int], text: str = "Run this.") -> Step:
    return Step(text=text, code=code, language="bash", citations=citations)


def make_draft(
    short_answer: list[Statement] = (), steps: list[Step] = (), outdated_note: str = "", answerable: bool = True
) -> AnswerDraft:
    return AnswerDraft(
        answerable=answerable,
        short_answer=list(short_answer),
        likely_cause=[],
        steps=list(steps),
        watch_out=[],
        outdated_note=outdated_note,
    )
