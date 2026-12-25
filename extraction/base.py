"""Core types for the extraction strategies."""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Protocol, Self

# Shared between extractors: a section heading that reads as a bibliography,
# regardless of the document format it came from.
BIBLIOGRAPHY_TITLE = re.compile(r"bibliography|works cited|\breferences\b", re.I)

# A paragraph that is nothing but ornament: asterisks, bullets, fleurons, or
# a line drawn with dashes. Dots are left out, since a line of them usually
# means words omitted, and so are stray marks such as a lone "?".
_ORNAMENT = re.compile(r"[\s*⁎⁑⁂∗✱•·∙●○◆◇■□❖❦❧☙✦✧★☆~#]+|(?:[-–—_=]\s*){3,}")  # noqa: RUF001


def noteref_marker(ref: str, anchor_text: str) -> str:
    """The ``[^ref]`` marker replacing an anchor whose own text was ``anchor_text``.

    Markup sometimes keeps the word-separating space inside the anchor
    (``Bogomils<sup>37 </sup>into``), so replacing the anchor wholesale
    would glue the two words together. That whitespace is re-emitted after
    the marker whichever side it sat on: the redaction layers' ``ANCHOR``
    swallows whitespace *before* a marker, so only a space after it
    survives the marker's removal.
    """
    spaced = anchor_text[:1].isspace() or anchor_text[-1:].isspace()
    return f"[^{ref}]" + (" " if spaced else "")


@dataclass
class Metadata:
    """Best-effort bibliographic facts about the source document, for tagging audio.

    Every field is optional and left ``None`` rather than guessed: a PDF's
    embedded metadata is as likely to hold a scanner job name as a real
    title, and an EPUB's Calibre conversion timestamp is not its publication
    date, so nothing here is inferred beyond what the document's own
    metadata literally states.
    """

    title: str | None = None
    author: str | None = None
    language: str | None = None
    year: str | None = None
    publisher: str | None = None


@dataclass
class Marked:
    """Something the running text points to with a marker instead of containing.

    One subclass per kind of content. ``text`` is what the document printed,
    and ``ref`` is unique among the book's entries of that kind.
    """

    ref: str
    text: str

    @property
    def marker(self) -> str:
        """What stands in the running text where this belongs."""
        raise NotImplementedError


@dataclass
class Footnote(Marked):
    """A footnote, its marker standing where the note was anchored.

    ``ref`` is the note's identifier in the source document.
    """

    @property
    def marker(self) -> str:
        return f"[^{self.ref}]"


@dataclass
class SceneBreak(Marked):
    """A division within a section, its marker a paragraph of its own.

    ``text`` is the ornament printed there, or empty for a rule or gap. What
    the break means is the kind of text's business: a novel changes scene at
    one, an essay may only be marking a quotation's missing lines. How a
    gap is told from ordinary spacing is in ``gaps.py``.
    """

    @property
    def marker(self) -> str:
        return f"[break {self.ref}]"


def mark_break(ornament: str, breaks: list[SceneBreak]) -> str:
    """Enter a break in the book's table and return the marker to print for it."""
    entry = SceneBreak(ref=f"b{len(breaks) + 1}", text=ornament)
    breaks.append(entry)
    return entry.marker


def is_ornament(paragraph: str) -> bool:
    return _ORNAMENT.fullmatch(paragraph) is not None


def put_back(text: str, entries: Iterable[Marked]) -> str:
    """``text`` as printed, each entry's own words in place of its marker.

    A paragraph left with nothing in it, as a drawn rule's is, goes.
    """
    restored = text
    for entry in entries:
        restored = restored.replace(entry.marker, entry.text)
    if restored == text:
        return text
    return "\n\n".join(part for part in restored.split("\n\n") if part.strip())


@dataclass
class BibliographyEntry:
    """One reference entry from a bibliography, correctly bounded.

    Verbatim, including any same-author continuation marker ("———.") the
    typesetting used in place of repeating a name — resolving that, like
    everything else about what an entry *means*, is redaction's job, not
    extraction's.
    """

    text: str


@dataclass
class Section:
    """One division of the book — chapter, introduction, front matter lump."""

    title: str
    text: str
    marked: list[Marked] = field(default_factory=list)
    bibliography: list[BibliographyEntry] = field(default_factory=list)

    @property
    def footnotes(self) -> list[Footnote]:
        return [entry for entry in self.marked if isinstance(entry, Footnote)]

    @property
    def breaks(self) -> list[SceneBreak]:
        return [entry for entry in self.marked if isinstance(entry, SceneBreak)]


@dataclass
class Extraction:
    """What an extractor produces: the book's sections in reading order."""

    sections: list[Section]

    @property
    def text(self) -> str:
        return "\n\n".join(section.text for section in self.sections if section.text)

    @property
    def footnotes(self) -> list[Footnote]:
        return [note for section in self.sections for note in section.footnotes]

    def putting_back(self, kind: type[Marked]) -> Self:
        """This extraction with one kind of entry printed again, not marked.

        For a kind of text that has no use for it. Extraction marks whatever
        it finds in every book, without knowing who will read it.
        """
        return replace(
            self,
            sections=[
                replace(
                    section,
                    text=put_back(section.text, (e for e in section.marked if isinstance(e, kind))),
                    marked=[e for e in section.marked if not isinstance(e, kind)],
                )
                for section in self.sections
            ],
        )


class Extractor(Protocol):
    """Strategy interface — one implementation per document format."""

    def extract(self, document: Path) -> Extraction: ...


class UnsupportedFormatError(Exception):
    def __init__(self, suffix: str) -> None:
        super().__init__(f"no extractor for {suffix or 'files without a suffix'}")
        self.suffix = suffix
