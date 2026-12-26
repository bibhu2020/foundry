"""Checks of texts that a model has written: numbers, quotes and references. A text that fails twice isn't used."""

import re
from collections.abc import Callable

from pydantic import BaseModel

from aica.clients import UnusableAnswer, Usage, add_usage, ask, is_refused
from aica.config import MAX_DRAFTS, QUOTE_WORDS

MARKS = re.compile(r"\s*\[(?:refs?|C\d+(?:, ?C\d+)*)\]")  # " [C1]", " [C1, C2]" or " [refs]"
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")  # 7 or 1,200 or 99.5

WRONG_NUMBER = "The number {number} is not in the figures."
WRONG_REFERENCE = "The reference {ref} does not exist."
QUOTE = "Paragraph {number} quotes a conversation. Say it in your own words."
MARK_IN_TEXT = "Paragraph {number} contains the mark {mark}. Marks belong only into refs."
FIX_IT = "\n\nYour last draft had these problems. Write it again without them:\n"


class Paragraph(BaseModel):
    """One paragraph, and the conversations it is based on."""

    text: str
    refs: list[str]  # such as "C3"


class Written(BaseModel):
    """A text as the model returns it."""

    paragraphs: list[Paragraph]


def numbers_in(value) -> set[str]:
    """All numbers in figures, as text and without a sign. A text says "3 fewer", not "-3"."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return {number for item in value for number in numbers_in(item)}
    if isinstance(value, int):
        return {str(abs(value))}
    return set()


def wrong_numbers(text: str, allowed: set[str], names: list[str]) -> list[str]:
    """The numbers in a text that aren't allowed. Names such as "Windows 11" don't count."""
    for name in sorted(names, key=len, reverse=True):
        text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", " ", text, flags=re.IGNORECASE)
    text = MARKS.sub(" ", text)
    numbers = [number.replace(",", "") for number in NUMBER.findall(text)]
    return [number for number in numbers if number not in allowed]


def word_groups(text: str) -> set[tuple[str, ...]]:
    """All groups of QUOTE_WORDS words that follow each other."""
    words = re.findall(r"\w+", text.lower())
    return {tuple(words[start : start + QUOTE_WORDS]) for start in range(len(words) - QUOTE_WORDS + 1)}


def has_quote(text: str, sources: list[str]) -> bool:
    """Whether QUOTE_WORDS words in the same order also stand in a source."""
    groups = word_groups(text)
    return any(groups & word_groups(source) for source in sources)


def problems(written: Written, allowed: set[str], names: list[str], refs: list[str], sources: list[str]) -> list[str]:
    """What is wrong with a text, in words that the model can use to correct it."""
    found = []
    for number, paragraph in enumerate(written.paragraphs, start=1):
        for wrong in wrong_numbers(paragraph.text, allowed, names):
            found.append(WRONG_NUMBER.format(number=wrong))
        for ref in paragraph.refs:
            if ref not in refs:
                found.append(WRONG_REFERENCE.format(ref=ref))
        words = re.findall(r"\w+", MARKS.sub(" ", paragraph.text))  # those in brackets are removed later
        for ref in refs:
            if ref in words:
                found.append(MARK_IN_TEXT.format(number=number, mark=ref))
        if has_quote(paragraph.text, sources):
            found.append(QUOTE.format(number=number))
    return found


async def write_checked(
    model, system: str, material: str, check: Callable[[Written], list[str]]
) -> tuple[Written | None, Usage]:
    """Let the model write, and check it. None if no draft is right."""
    note = ""
    usage = Usage()
    for _ in range(MAX_DRAFTS):
        try:
            written, used = await ask(model, Written, system, material + note)
        except UnusableAnswer as error:
            usage = add_usage(usage, error.usage)
            continue
        except Exception as error:
            if is_refused(error):
                return None, usage  # the content filter would refuse the same material again
            raise
        usage = add_usage(usage, used)
        found = check(written)
        if not found:
            return written, usage
        note = FIX_IT + "\n".join(found)
    return None, usage
