"""Cut a story into numbered pieces, so a model can label it without quoting it.

A paragraph is cut wherever speech starts or stops, going by the book's own
quotation marks. The pieces always join back into exactly the paragraph they
came from, so whatever a model says about piece 12, the words are the
author's.

A book with no quotation marks (McCarthy) is cut into sentences instead. What
that can't separate is a sentence holding both speech and narration ("Yeah,
he said").
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass

from redaction.base import Script

# Fewer openings than this per thousand words, and the marks aren't how the
# book shows speech. The sparsest marked novel so far (Flatland) has eight.
_MARKED_DENSITY = 1.0
# After "?" or "!" a small letter still starts a new piece: You do? said John.
_SENTENCE_END = re.compile(
    r"[?!]+[\"'”’)\]]*\s+|[.…]+[\"'”’)\]]*\s+(?=[^\sa-z])"  # noqa: RUF001
)
_WORD = re.compile(r"\w")
# A closing single quote follows punctuation. Without that it is probably an
# apostrophe: the boys' coats.
_STOPS = ".,;:!?…—–-"  # noqa: RUF001


@dataclass(frozen=True)
class Piece:
    text: str  # with the spacing around it, so that pieces join back exactly
    quoted: bool


def quotation_marks(script: Script) -> str | None:
    """The mark that opens speech in this book, or ``None`` if none does."""
    text = "\n".join(u.text for section in script.sections for u in section.utterances)
    counts = {
        "“": text.count("“"),
        '"': text.count('"') // 2,
        "‘": text.count("‘"),  # noqa: RUF001
    }
    mark = max(counts, key=lambda found: counts[found])
    return mark if counts[mark] * 1000 >= _MARKED_DENSITY * len(text.split()) else None


def cut(paragraph: str, mark: str | None) -> list[Piece]:
    """The pieces of one paragraph. Joined back together they are the paragraph."""
    if mark is None:
        ends = [match.end() for match in _SENTENCE_END.finditer(paragraph)]
        spans = [(end, False) for end in [*ends, len(paragraph)]]
    else:
        spans = list(_speech(paragraph, mark))
    pieces: list[Piece] = []
    start = 0
    for end, quoted in spans:
        if end <= start:
            continue
        piece = Piece(paragraph[start:end], quoted)
        start = end
        if pieces and not _WORD.search(piece.text):
            # A stray dash or bracket: nothing to say, so it stays with its neighbour.
            pieces[-1] = Piece(pieces[-1].text + piece.text, pieces[-1].quoted)
        elif pieces and not _WORD.search(pieces[-1].text):
            pieces[-1] = Piece(pieces[-1].text + piece.text, piece.quoted)
        else:
            pieces.append(piece)
    return pieces


def _speech(text: str, mark: str) -> Iterator[tuple[int, bool]]:
    """Where each stretch ends, and whether it was speech.

    Speech with no closing mark runs to the end of the paragraph: that is how
    a speech several paragraphs long is printed. A closing mark with nothing
    open ends speech that began in an earlier paragraph.
    """
    position = 0
    while position < len(text):
        opening = _find_opening(text, mark, position)
        closing = _find_closing(text, mark, position)
        if closing is not None and (opening is None or closing < opening):
            yield closing, bool(_WORD.search(text[position:closing]))
            position = closing
            continue
        if opening is None:
            break
        yield opening, False
        end = _find_closing(text, mark, opening + 1)
        yield (len(text) if end is None else end), True
        position = len(text) if end is None else end
    yield len(text), False


def _find_opening(text: str, mark: str, start: int) -> int | None:
    if mark != '"':
        found = text.find(mark, start)
        return None if found < 0 else found
    for match in re.finditer('"', text[start:]):
        at = start + match.start()
        if _opens(text, at):
            return at
    return None


def _find_closing(text: str, mark: str, start: int) -> int | None:
    """Just past the next closing mark at or after ``start``."""
    if mark == "“":
        found = text.find("”", start)
        return None if found < 0 else found + 1
    if mark == '"':
        for match in re.finditer('"', text[start:]):
            at = start + match.start()
            if not _opens(text, at):
                return at + 1
        return None
    # Single quotes double as apostrophes, so only look when speech is open.
    opened = text.rfind(mark, 0, start) == start - 1 and start > 0
    if not opened:
        return None
    limit = text.find(mark, start)
    stretch = text[start : limit if limit >= 0 else len(text)]
    ends = [m.start() for m in re.finditer(r"’(?!\w)", stretch)]  # noqa: RUF001
    for at in ends:
        if at and stretch[at - 1] in _STOPS:
            return start + at + 1
    return start + ends[0] + 1 if ends else None


def _opens(text: str, at: int) -> bool:
    """Whether a straight quote opens speech: something follows it, nothing leads into it."""
    after = text[at + 1 : at + 2]
    before = text[at - 1 : at] if at else ""
    return bool(after) and not after.isspace() and (not before or before in " \n\t([—–-'")  # noqa: RUF001
