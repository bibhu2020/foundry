"""Turns a file into text sections and metadata."""

import asyncio
import io
import re
from dataclasses import dataclass
from pathlib import PurePosixPath

import docx
import frontmatter
import pdfplumber
import pptx
from docx.table import Table as WordTable
from PIL import Image
from pptx.shapes.group import GroupShape
from pptx.shapes.picture import Picture

from srebuddy.config import APPLICATIONS
from srebuddy.ingest.images import describe
from srebuddy.models import Change, Document, Section

IMAGE_ENDINGS = (".png", ".jpg", ".jpeg")
FILE_ENDINGS = (".md", ".docx", ".pptx", ".pdf", *IMAGE_ENDINGS)
MIN_IMAGE_PIXELS = 100  # smaller images inside documents are icons and logos
PDF_DRAWING_DPI = 150


@dataclass
class Part:
    """A part of a Word, PowerPoint, PDF or image file. It has either text or an image."""

    heading: str
    text: str = ""
    image: bytes = b""


@dataclass
class FileContent:
    """What was read from a file, before its images are described."""

    title: str
    keywords: str  # a file property, such as "Meridian; Approved; sample"
    doc_type: str  # a file property
    parts: list[Part]


async def extract(content: bytes, change: Change) -> Document:
    """Read one document. Metadata that it doesn't state is taken from its path and date."""
    ending = PurePosixPath(change.path).suffix.lower()
    if ending == ".md":
        return extract_markdown(content.decode("utf-8-sig"), change)

    # The parsers aren't asynchronous, so they run in a thread
    if ending == ".docx":
        file = await asyncio.to_thread(read_word, content)
    elif ending == ".pptx":
        file = await asyncio.to_thread(read_powerpoint, content)
    elif ending == ".pdf":
        file = await asyncio.to_thread(read_pdf, content)
    elif ending in IMAGE_ENDINGS:
        file = FileContent(title="", keywords="", doc_type="", parts=[Part("", image=content)])
    else:
        raise ValueError(f"Unsupported file type: {ending}")

    sections = []
    for part in file.parts:
        if part.image:
            sections.append(Section(part.heading, await describe(part.image), True))
        elif part.text.strip():
            sections.append(Section(part.heading, part.text.strip(), False))
    return make_document(file, sections, change)


def make_document(file: FileContent, sections: list[Section], change: Change) -> Document:
    """Add the metadata: from the file's properties, the line under its title, or its path and date."""
    first_text = ""
    if file.parts:
        first_text = file.parts[0].text
    known_application, known_status = read_keywords(file.keywords)
    line_application, line_doc_type, line_status, line_date = read_details_line(first_text)
    return Document(
        title=file.title or PurePosixPath(change.path).stem,
        application=known_application or line_application or guess_application(change.path),
        doc_type=file.doc_type or line_doc_type or guess_doc_type(change.path),
        status=known_status or line_status or guess_status(change.path),
        document_date=line_date or find_review_date(first_text) or change.modified,
        sections=sections,
    )


# --- Markdown ---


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
            headings = enter_heading(headings, level, name)
        sections.append(Section(" > ".join(headings.values()), "", False))

    for section in sections:
        section.text = section.text.strip("\n")
    sections_with_text = [section for section in sections if section.text.strip()]
    return title, sections_with_text


def enter_heading(headings: dict[int, str], level: int, name: str) -> dict[int, str]:
    """The current heading of each level, after a new heading."""
    headings_above = {above: headings[above] for above in headings if above < level}
    return {**headings_above, level: name}


# --- Word ---


def read_word(content: bytes) -> FileContent:
    """Read a Word file: paragraphs, tables and images in order, with a new part for each heading."""
    file = docx.Document(io.BytesIO(content))
    title = ""
    headings = {}
    parts = [Part("")]
    for block in file.iter_inner_content():
        if isinstance(block, WordTable):
            rows = [[cell.text for cell in row.cells] for row in block.rows]
            parts[-1].text += make_table(rows) + "\n\n"
        else:
            style = block.style.name
            text = block.text.replace("\t", " ").strip()
            heading = re.match(r"Heading (\d)", style)
            if style == "Title" and not title:
                title = text  # every chunk starts with the title anyway
            elif heading and text:
                headings = enter_heading(headings, int(heading[1]), text)
                parts.append(Part(" > ".join(headings.values())))
            elif text:
                parts[-1].text += make_list_mark(style) + text + "\n\n"

        images = [file.part.related_parts[id].blob for id in block._element.xpath(".//a:blip/@r:embed")]
        for image in images:
            if is_large_enough(image):
                current_heading = parts[-1].heading
                parts.append(Part(current_heading, image=image))
                parts.append(Part(current_heading))  # for the text after the image

    properties = file.core_properties
    first_heading = next((part.heading for part in parts if part.heading), "")
    return FileContent(
        title=properties.title or title or first_heading,
        keywords=properties.keywords,
        doc_type=properties.category or properties.subject,
        parts=parts,
    )


def make_list_mark(style: str) -> str:
    """The Markdown mark for a Word list style, such as "List Bullet", or "" for other styles."""
    if style.startswith("List Number"):
        return "1. "
    if style.startswith("List"):
        return "- "
    return ""


# --- PowerPoint ---


def read_powerpoint(content: bytes) -> FileContent:
    """Read a PowerPoint file, with one part for each slide and one for each image."""
    file = pptx.Presentation(io.BytesIO(content))
    parts = []
    for slide in file.slides:
        heading = ""
        if slide.shapes.title is not None:
            heading = clean_slide_text(slide.shapes.title.text_frame.text)
        texts = []
        tables = []
        images = []
        for shape in list_shapes(slide.shapes):
            if isinstance(shape, Picture):
                images.append(shape.image.blob)
            elif shape.has_table:
                tables.append(make_table([[cell.text for cell in row.cells] for row in shape.table.rows]))
            elif shape.has_text_frame and shape != slide.shapes.title:
                texts.append(clean_slide_text(shape.text_frame.text))
        notes = []
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            notes = [clean_slide_text(slide.notes_slide.notes_text_frame.text)]

        parts.append(Part(heading, "\n\n".join(texts + tables + notes)))
        for image in images:
            if is_large_enough(image):
                parts.append(Part(heading, image=image))

    properties = file.core_properties
    first_heading = next((part.heading for part in parts if part.heading), "")
    return FileContent(
        title=properties.title or first_heading,
        keywords=properties.keywords,
        doc_type=properties.category or properties.subject,
        parts=parts,
    )


def list_shapes(shapes) -> list:
    """The shapes of a slide in order, with the shapes inside groups."""
    results = []
    for shape in shapes:
        if isinstance(shape, GroupShape):
            results.extend(list_shapes(shape.shapes))
        else:
            results.append(shape)
    return results


def clean_slide_text(text: str) -> str:
    """PowerPoint uses a vertical tab for a line break inside a paragraph."""
    return text.replace("\v", "\n").strip()


# --- PDF ---


def read_pdf(content: bytes) -> FileContent:
    """Read a PDF file, with one part for each page and one for each image."""
    parts = []
    with pdfplumber.open(io.BytesIO(content)) as file:
        properties = file.metadata
        for page in file.pages:
            heading = f"Page {page.page_number}"
            text = read_page_text(page)
            if not text:  # a scan
                parts.append(Part(heading, image=draw(page)))
                continue
            parts.append(Part(heading, text))
            for image in page.images:
                width, height = image["srcsize"]
                if width >= MIN_IMAGE_PIXELS and height >= MIN_IMAGE_PIXELS:
                    parts.append(Part(heading, image=draw(crop_to_image(page, image))))

    first_line = ""
    if parts and parts[0].text:
        first_line = parts[0].text.splitlines()[0]
    return FileContent(
        title=properties.get("Title") or first_line,
        keywords=properties.get("Keywords") or "",
        doc_type=properties.get("Category") or properties.get("Subject") or "",
        parts=parts,
    )


def read_page_text(page: pdfplumber.page.Page) -> str:
    """The text and tables of a page, from top to bottom."""
    tables = page.find_tables()
    text_page = page
    pieces = []  # (distance from the top, text)
    for table in tables:
        text_page = text_page.outside_bbox(table.bbox)
        pieces.append((table.bbox[1], "\n" + make_table(table.extract()) + "\n"))
    for line in text_page.extract_text_lines():
        text = line["text"].replace("(cid:127)", "-")  # how a bullet looks if its font has no name for it
        pieces.append((line["top"], text))
    pieces.sort(key=lambda piece: piece[0])
    return "\n".join(text for _, text in pieces).strip()


def crop_to_image(page: pdfplumber.page.Page, image: dict) -> pdfplumber.page.Page:
    """The part of a page that an image covers. Some images reach beyond the page."""
    left = max(image["x0"], page.bbox[0])
    top = max(image["top"], page.bbox[1])
    right = min(image["x1"], page.bbox[2])
    bottom = min(image["bottom"], page.bbox[3])
    return page.crop((left, top, right, bottom))


def draw(page: pdfplumber.page.Page) -> bytes:
    """A page, or a part of one, as a PNG image."""
    output = io.BytesIO()
    page.to_image(resolution=PDF_DRAWING_DPI).original.save(output, format="PNG")
    return output.getvalue()


# --- tables and images ---


def make_table(rows: list[list[str | None]]) -> str:
    """A Markdown table, or a code block if there is only one cell, because our files show commands that way."""
    if len(rows) == 1 and len(rows[0]) == 1:
        return f"```\n{(rows[0][0] or '').strip()}\n```"

    lines = []
    for row in rows:
        cells = [" ".join((cell or "").split()).replace("|", "\\|") for cell in row]
        lines.append(f"| {' | '.join(cells)} |")
    lines.insert(1, "|" + " --- |" * len(rows[0]))
    return "\n".join(lines)


def is_large_enough(image: bytes) -> bool:
    """Whether an image inside a document is more than an icon."""
    with Image.open(io.BytesIO(image)) as opened:
        return min(opened.size) >= MIN_IMAGE_PIXELS


# --- metadata ---


def read_keywords(keywords: str) -> tuple[str, str]:
    """The application and status from "Meridian; Approved; sample". Other keywords say nothing about them."""
    words = [word.strip() for word in re.split("[;,]", keywords)]
    if len(words) >= 2 and is_application(words[0]):
        return words[0], words[1]
    return "", ""


def read_details_line(text: str) -> tuple[str, str, str, str]:
    """Application, type, status and date from the line under the title.

    For example "Meridian | Postmortem | Final | Last reviewed 2026-07-09". Slides leave out "Last reviewed".
    """
    for line in text.strip().splitlines()[:5]:
        words = [word.strip() for word in line.split("|")]
        if len(words) == 4 and is_application(words[0]):
            date = re.search(r"\d{4}-\d{2}-\d{2}", words[3])
            return words[0], words[1], words[2], date[0] if date else ""
    return "", "", "", ""


def is_application(name: str) -> bool:
    """Whether this is a name that the search filter knows."""
    return name in (*APPLICATIONS, "AgenticAI", "All")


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
