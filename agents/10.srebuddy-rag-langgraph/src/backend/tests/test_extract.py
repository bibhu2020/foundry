"""Tests for reading documents. The Office and PDF files are made here, and no image is sent to a model."""

import asyncio
import ctypes
import io

import docx
import frontmatter
import pdfplumber
import pptx
import pypdfium2
import pypdfium2.raw as pdfium
import pytest
from PIL import Image
from srebuddy.config import DATA_DIR, SOURCES
from srebuddy.ingest import extract as extract_module
from srebuddy.ingest.extract import extract
from srebuddy.ingest.folder import list_changes
from srebuddy.models import Change, Document


@pytest.fixture(autouse=True)
def described_images(monkeypatch) -> list[bytes]:
    """The images that would have been sent to the model."""
    images = []

    async def describe(image):
        images.append(image)
        return f"image {len(images)}"

    monkeypatch.setattr(extract_module, "describe", describe)
    return images


def read(content: str | bytes, path: str = "general/some-page.md") -> Document:
    change = Change(path, path, "upsert", "", "2026-01-02", {})
    if isinstance(content, str):
        content = content.encode()
    return asyncio.run(extract(content, change))


def save(file) -> bytes:
    """The bytes of a Word or PowerPoint file."""
    output = io.BytesIO()
    file.save(output)
    return output.getvalue()


def make_image(size: int, format: str = "PNG") -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (size, size), "red").save(output, format=format)
    return output.getvalue()


def make_pdf_with_text_and_image() -> bytes:
    """One page with the text "Hello" and an image that reaches beyond the right edge."""
    file = pypdfium2.PdfDocument.new()
    page = file.new_page(300, 300)
    image = pypdfium2.PdfImage.new(file)
    image.load_jpeg(io.BytesIO(make_image(200, "JPEG")))
    image.set_matrix(pypdfium2.PdfMatrix().scale(100, 100).translate(250, 50))
    page.insert_obj(image)
    text = pdfium.FPDFPageObj_NewTextObj(file, b"Helvetica", 12)
    letters = ctypes.create_string_buffer("Hello\0".encode("utf-16-le"))
    pdfium.FPDFText_SetText(text, ctypes.cast(letters, pdfium.FPDF_WIDESTRING))
    pdfium.FPDFPageObj_Transform(text, 1, 0, 0, 1, 50, 250)
    pdfium.FPDFPage_InsertObject(page, text)
    page.gen_content()
    return save(file)


def read_properties(path) -> tuple[str, str, str]:
    """The title, keywords and subject in a file's properties."""
    if path.suffix == ".pdf":
        with pdfplumber.open(path) as file:
            return file.metadata["Title"], file.metadata["Keywords"], file.metadata["Subject"]
    file = docx.Document(path) if path.suffix == ".docx" else pptx.Presentation(path)
    return file.core_properties.title, file.core_properties.keywords, file.core_properties.subject


# --- samples ---


def test_all_samples_are_read():
    counts = [len(list_changes(DATA_DIR / source, source, {})) for source in SOURCES]
    assert counts == [50, 50]


@pytest.mark.parametrize("source", SOURCES)
def test_metadata_of_office_and_pdf_samples(source):
    for change in list_changes(DATA_DIR / source, source, {}):
        file = DATA_DIR / source / change.path
        if file.suffix not in (".docx", ".pptx", ".pdf"):
            continue
        title, keywords, subject = read_properties(file)
        document = read(file.read_bytes(), change.path)
        assert document.title == title
        assert [document.application, document.status] == keywords.replace(";", ",").split(", ")[:2]
        assert document.doc_type == subject
        assert document.document_date in document.sections[0].text  # it is in the line under the title
        assert "(cid:" not in "".join(section.text for section in document.sections)


@pytest.mark.parametrize("source", SOURCES)
def test_metadata_of_image_samples(source):
    for change in list_changes(DATA_DIR / source, source, {}):
        if not change.path.endswith((".png", ".jpg")):
            continue
        document = read((DATA_DIR / source / change.path).read_bytes(), change.path)
        assert document.title in change.path
        assert document.status == "Current"
        assert [section.is_generated for section in document.sections] == [True]


@pytest.mark.parametrize("source", SOURCES)
def test_metadata_of_markdown_samples(source):
    changes = [change for change in list_changes(DATA_DIR / source, source, {}) if change.path.endswith(".md")]
    assert changes
    for change in changes:
        text = (DATA_DIR / source / change.path).read_text()
        expected = frontmatter.loads(text)
        document = read(text, change.path)
        assert document.title == expected["title"]
        assert document.application == expected["application"]
        assert document.doc_type == expected["doc_type"]
        assert document.status == expected["status"]
        assert document.document_date == str(expected["last_reviewed"])
        assert document.sections


# --- Markdown ---


def test_sections_have_the_path_of_their_headings():
    document = read("# Page\n\nIntro\n\n## Restart\n\nDo it\n\n### Verify\n\nLook\n\n## Other\n\nMore")
    sections = [(section.heading, section.text) for section in document.sections]
    assert document.title == "Page"
    assert sections == [("", "Intro"), ("Restart", "Do it"), ("Restart > Verify", "Look"), ("Other", "More")]


def test_a_comment_in_a_code_block_is_not_a_heading():
    document = read("## Run\n\n```bash\n# first\nls\n```\n\n## Next\n\ntext")
    assert [section.heading for section in document.sections] == ["Run", "Next"]
    assert document.sections[0].text == "```bash\n# first\nls\n```"


def test_missing_metadata_comes_from_the_path_and_the_text():
    document = read("Last reviewed: 2026-03-04\n\ntext", "agenticai/news-superseded.md")
    assert document.title == "news-superseded"
    assert document.application == "AgenticAI"
    assert document.doc_type == "agenticai"
    assert document.status == "Superseded"
    assert document.document_date == "2026-03-04"


def test_the_most_exact_application_name_wins():
    assert read("text", "general/agenticai-news-outage.md").application == "AgenticAI News"


def test_defaults_when_nothing_is_known():
    document = read("text", "page.md")
    assert document.application == "All"
    assert document.doc_type == "Reference"
    assert document.status == "Current"
    assert document.document_date == "2026-01-02"


def test_other_file_types_are_refused():
    with pytest.raises(ValueError, match="Unsupported"):
        read("text", "program.exe")


# --- Word ---


def test_word_keeps_the_order_of_text_tables_and_images(described_images):
    file = docx.Document()
    file.add_heading("My page", 0)  # the Title style
    file.add_heading("Restart", 1)
    file.add_paragraph("Do this:")
    file.add_paragraph("first", style="List Number")
    file.add_paragraph("note", style="List Bullet")
    file.add_table(1, 1).cell(0, 0).text = "ls -l\npwd"
    file.add_picture(io.BytesIO(make_image(100)))
    file.add_paragraph("After the image")
    file.add_heading("Verify", 2)
    table = file.add_table(2, 2)
    for cell, text in zip(table._cells, ["A", "B", "a | b", "two\nlines"], strict=True):
        cell.text = text
    file.add_picture(io.BytesIO(make_image(99)))  # an icon

    document = read(save(file), "page.docx")
    sections = [(section.heading, section.text, section.is_generated) for section in document.sections]
    assert document.title == "My page"
    assert sections == [
        ("Restart", "Do this:\n\n1. first\n\n- note\n\n```\nls -l\npwd\n```", False),
        ("Restart", "image 1", True),
        ("Restart", "After the image", False),
        ("Restart > Verify", "| A | B |\n| --- | --- |\n| a \\| b | two lines |", False),
    ]
    assert len(described_images) == 1


# --- PowerPoint ---


def test_powerpoint_has_one_section_for_each_slide(described_images):
    file = pptx.Presentation()
    slide = file.slides.add_slide(file.slide_layouts[5])  # with a title only
    slide.shapes.title.text = "Risks"
    slide.shapes.add_table(1, 1, 0, 0, 100, 100).table.cell(0, 0).text = "ls -l"
    slide.shapes.add_picture(io.BytesIO(make_image(100)), 0, 0)
    slide.shapes.add_picture(io.BytesIO(make_image(99)), 0, 0)
    group = slide.shapes.add_group_shape()
    group.shapes.add_textbox(0, 0, 100, 100).text_frame.text = "In a group"
    slide.notes_slide.notes_text_frame.text = "A note"

    document = read(save(file), "deck.pptx")
    sections = [(section.heading, section.text, section.is_generated) for section in document.sections]
    assert sections == [("Risks", "In a group\n\n```\nls -l\n```\n\nA note", False), ("Risks", "image 1", True)]
    assert len(described_images) == 1


# --- PDF and images ---


def test_a_scanned_pdf_is_described_as_an_image(described_images):
    document = read(make_image(300, "PDF"), "scan.pdf")
    assert [(section.heading, section.text) for section in document.sections] == [("Page 1", "image 1")]
    assert document.sections[0].is_generated
    assert Image.open(io.BytesIO(described_images[0])).format == "PNG"


def test_an_image_inside_a_pdf_gets_its_own_section(described_images):
    document = read(make_pdf_with_text_and_image(), "page.pdf")
    sections = [(section.heading, section.text, section.is_generated) for section in document.sections]
    assert document.title == "Hello"
    assert sections == [("Page 1", "Hello", False), ("Page 1", "image 1", True)]
    width, height = Image.open(io.BytesIO(described_images[0])).size
    assert width == height / 2  # only the half that is on the page


def test_a_pdf_table_stays_between_the_text_around_it():
    file = DATA_DIR / "wiki" / "general" / "rotate-secrets-sop.pdf"
    text = read(file.read_bytes(), "general/rotate-secrets-sop.pdf").sections[0].text
    before = text.index("Where each secret lives")
    table = text.index("| App | Source of truth |")
    after = text.index("1. Create the new secret")
    assert before < table < after


def test_an_image_file_is_one_generated_section(described_images):
    image = make_image(50)  # small, but it is the whole document
    document = read(image, "meridian/request-path.png")
    assert (document.title, document.application) == ("request-path", "Meridian")
    assert described_images == [image]


# --- metadata ---


def test_ordinary_keywords_are_not_an_application():
    file = docx.Document()
    file.core_properties.keywords = "budget; finance"
    file.add_paragraph("text")
    document = read(save(file), "northwind/costs.docx")
    assert (document.application, document.status) == ("Northwind", "Current")


def test_missing_properties_come_from_the_line_under_the_title():
    file = docx.Document()
    file.core_properties.keywords = ""
    file.add_paragraph("Meridian  |  Postmortem  |  Superseded  |  Last reviewed 2026-07-09")
    document = read(save(file), "general/page.docx")
    assert (document.application, document.doc_type) == ("Meridian", "Postmortem")
    assert (document.status, document.document_date) == ("Superseded", "2026-07-09")
