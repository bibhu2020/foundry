"""Turns a file into text sections and metadata."""

import re
from pathlib import PurePosixPath

import frontmatter

from srebuddy.config import APPLICATIONS
from srebuddy.models import Change, Document, Section

FILE_ENDINGS = (".md",)


async def extract(content: bytes, change: Change) -> Document:
    """Read one document. Metadata that it doesn't state is taken from its path and date."""
    ending = PurePosixPath(change.path).suffix.lower()
    if ending == ".md":
        return extract_markdown(content.decode("utf-8-sig"), change)
    raise ValueError(f"Unsupported file type: {ending}")


def extract_markdown(content: str, change: Change) -> Document:
    """Read a Markdown file with its front matter."""
    page = frontmatter.loads(content)
    title, sections = split_at_headings(page.content)
    file_name = PurePosixPath(change.path).stem
    return Document(
        title=page.get("title") or title or file_name,
        application=page.get("application") or guess_application(change.path),
        doc_type=page.get("doc_type") or guess_doc_type(change.path),
        status=page.get("status") or guess_status(change.path),
        document_date=str(page.get("last_reviewed") or find_review_date(page.content) or change.modified),
        sections=sections,
    )


def split_at_headings(text: str) -> tuple[str, list[Section]]:
    """The title of the page, which is its first # heading, and the sections with text."""
    title = ""
    headings = {}  # the current heading of each level, for example {2: "Restart", 3: "Verify"}
    sections = [Section("", "", False)]
    in_code = False
    for line in text.splitlines():
        if line.strip().startswith(("```", "~~~")):
            in_code = not in_code
        heading = re.match(r"(#{1,6})\s+(.+)", line)  # "## Restart"
        if in_code or not heading:
            sections[-1].text += line + "\n"
            continue

        level = len(heading[1])
        name = heading[2].strip()
        if level == 1 and not title:
            title = name  # every chunk starts with the title anyway, so it isn't repeated in the headings
        else:
            headings = {above: headings[above] for above in headings if above < level}
            headings[level] = name
        sections.append(Section(" > ".join(headings.values()), "", False))

    for section in sections:
        section.text = section.text.strip("\n")
    sections_with_text = [section for section in sections if section.text.strip()]
    return title, sections_with_text


def guess_application(path: str) -> str:
    """The application that a folder or the file name mentions."""
    for name in (*APPLICATIONS, "AgenticAI"):
        for part in PurePosixPath(path).parts:
            # "agenticai-news-2026" mentions "AgenticAI News"
            letters = re.sub(r"[^a-z0-9]", "", part.lower())
            if name.lower().replace(" ", "") in letters:
                return name
    return "All"


def guess_doc_type(path: str) -> str:
    """The name of the folder."""
    return PurePosixPath(path).parent.name or "Reference"


def guess_status(path: str) -> str:
    """Superseded if the file name says so."""
    if "superseded" in PurePosixPath(path).name.lower():
        return "Superseded"
    return "Current"


def find_review_date(text: str) -> str:
    """The "Last reviewed" date in the first 5 lines, or "" if there is none."""
    first_lines = "\n".join(text.strip().splitlines()[:5])
    match = re.search(r"last reviewed:?\s*(\d{4}-\d{2}-\d{2})", first_lines, re.IGNORECASE)
    if not match:
        return ""
    return match[1]
