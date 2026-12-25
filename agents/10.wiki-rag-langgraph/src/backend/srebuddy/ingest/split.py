"""Splits a document into chunks for the index.

A short section stays whole, and short neighbours share a chunk. A long section is cut into blocks
(paragraphs, lists, tables, code), and as many blocks as fit go into each chunk.
"""

import re
from dataclasses import dataclass

from langchain_text_splitters import RecursiveCharacterTextSplitter

from srebuddy.config import CHUNK_MAX_TOKENS, CHUNK_TARGET_TOKENS, INACTIVE_STATUSES, count_tokens
from srebuddy.models import Change, Chunk, Document, Section, make_document_id

CODE_MARKS = ("```", "~~~")


@dataclass
class Block:
    """A part of a section that should stay whole."""

    kind: str  # "text", "list", "table" or "code"
    text: str


def split(document: Document, change: Change, source_type: str) -> list[Chunk]:
    """The chunks of a document, without their vectors."""
    document_id = make_document_id(source_type, change.native_id)
    chunks = []
    for number, section in enumerate(make_chunk_sections(document)):
        chunk = Chunk(
            id=f"{document_id}-{number}",
            document_id=document_id,
            chunk_number=number,
            source_type=source_type,
            doc_type=document.doc_type,
            application=document.application,
            title=document.title,
            section=section.heading,
            content=make_content(document, section.heading, section.text),
            url=change.url,
            document_date=document.document_date,
            is_active=document.status not in INACTIVE_STATUSES,
            is_generated=section.is_generated,
        )
        chunks.append(chunk)
    return chunks


def make_content(document: Document, heading: str, text: str) -> str:
    """The text of a chunk. "Restart the Space" means little without the title and application."""
    return f"{document.title} ({document.application})\n{heading}\n\n{text}"


def is_short(document: Document, heading: str, text: str) -> bool:
    """Whether a chunk with this text stays within the target size."""
    return count_tokens(make_content(document, heading, text)) <= CHUNK_TARGET_TOKENS


# --- sections ---


def make_chunk_sections(document: Document) -> list[Section]:
    """One section for each chunk: short neighbours joined, long ones cut."""
    results = []
    can_join = False  # whether the last result is short, so that the next section may be added to it
    for section in document.sections:
        if not is_short(document, section.heading, section.text):
            results.extend(cut_section(document, section))
            can_join = False
            continue

        if can_join and results[-1].is_generated == section.is_generated:
            last = results[-1]
            joined_text = f"{last.text}\n\n{section.heading}\n\n{section.text}"
            if is_short(document, last.heading, joined_text):
                results[-1] = Section(last.heading, joined_text, last.is_generated)
                continue

        results.append(section)
        can_join = True
    return results


def cut_section(document: Document, section: Section) -> list[Section]:
    """A long section in several parts with the same heading."""
    # 10 to spare: joined texts can need slightly more tokens than their parts
    max_tokens = CHUNK_MAX_TOKENS - count_tokens(make_content(document, section.heading, "")) - 10

    pieces = []
    for block in join_code_with_text(find_blocks(section.text)):
        pieces.extend(cut_block(block, max_tokens))

    texts = []
    for piece in pieces:
        if texts and is_short(document, section.heading, f"{texts[-1]}\n\n{piece}"):
            texts[-1] = f"{texts[-1]}\n\n{piece}"
        else:
            texts.append(piece)
    return [Section(section.heading, text, section.is_generated) for text in texts]


# --- blocks ---


def find_blocks(text: str) -> list[Block]:
    """The paragraphs, whole lists, whole tables and whole code blocks of a text."""
    blocks = []
    in_code = False
    after_empty_line = False
    for line in text.splitlines():
        if in_code:
            blocks[-1].text += "\n" + line
            in_code = not line.startswith(CODE_MARKS)
            continue
        if not line.strip():
            after_empty_line = True
            continue

        kind = get_line_kind(line)
        if blocks and continues_block(blocks[-1], line, kind, after_empty_line):
            separator = "\n\n" if after_empty_line else "\n"
            blocks[-1].text += separator + line
        else:
            blocks.append(Block(kind, line))
            in_code = kind == "code"
        after_empty_line = False
    return blocks


def get_line_kind(line: str) -> str:
    """The kind of block that a line belongs to."""
    if line.startswith(CODE_MARKS):
        return "code"
    if line.startswith("|"):
        return "table"
    if is_list_item(line):
        return "list"
    return "text"


def is_list_item(line: str) -> bool:
    """Whether a line starts a list item, such as "- text" or "1. text"."""
    return bool(re.match(r"([-*+]|\d+[.)])\s", line))


def continues_block(block: Block, line: str, kind: str, after_empty_line: bool) -> bool:
    """Whether a line belongs to the block before it."""
    if block.kind == "code" or kind == "code":
        return False
    if block.kind == "list" and (kind == "list" or line.startswith((" ", "\t"))):
        return True  # the next item, or an indented line that belongs to the item, even code
    return kind == block.kind and not after_empty_line


def join_code_with_text(blocks: list[Block]) -> list[Block]:
    """Keep a command together with the sentence or step before it, if both fit into one chunk."""
    joined = []
    for block in blocks:
        if joined and block.kind == "code" and joined[-1].kind in ("text", "list"):
            text = f"{joined[-1].text}\n\n{block.text}"
            if count_tokens(text) <= CHUNK_TARGET_TOKENS:
                joined[-1] = Block(joined[-1].kind, text)
                continue
        joined.append(block)
    return joined


def cut_block(block: Block, max_tokens: int) -> list[str]:
    """The text of the block, or pieces of it if it is too long for one chunk."""
    if count_tokens(block.text) <= max_tokens:
        return [block.text]

    lines = block.text.splitlines()
    if block.kind == "table":
        header = "\n".join(lines[:2]) + "\n"
        pieces = pack(lines[2:], max_tokens, before=header, after="")
    elif block.kind == "code":
        pieces = pack(lines[1:-1], max_tokens, before=lines[0] + "\n", after="\n" + lines[-1])
    elif block.kind == "list":
        pieces = pack(find_list_items(lines), max_tokens, before="", after="")
    else:
        pieces = [block.text]

    # Long paragraphs, and single rows or items that are too long by themselves
    splitter = RecursiveCharacterTextSplitter(chunk_size=max_tokens, chunk_overlap=0, length_function=count_tokens)
    results = []
    for piece in pieces:
        if count_tokens(piece) <= max_tokens:
            results.append(piece)
        else:
            results.extend(splitter.split_text(piece))
    return results


def find_list_items(lines: list[str]) -> list[str]:
    """The items of a list, each with the lines that belong to it."""
    items = []
    for line in lines:
        if is_list_item(line) or not items:
            items.append(line)
        else:
            items[-1] += "\n" + line
    return items


def pack(rows: list[str], max_tokens: int, before: str, after: str) -> list[str]:
    """Put as many rows as fit into each piece. Each piece gets the same text before and after its rows."""
    pieces = []
    current_rows = []
    for row in rows:
        longer = before + "\n".join([*current_rows, row]) + after
        if current_rows and count_tokens(longer) > max_tokens:
            pieces.append(before + "\n".join(current_rows) + after)
            current_rows = []
        current_rows.append(row)
    pieces.append(before + "\n".join(current_rows) + after)
    return pieces
