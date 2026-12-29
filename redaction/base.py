"""Core types for the redactional layers.

The name means what it looks like: redaction criticism studies how editors
wove their sources into a single running text, and that is this module's
job — rework the extracted text and its footnotes, layer by layer, into a
script fit to be read aloud. Each layer is a ``Redactor``; the layers are
applied in order and each leaves the script closer to performable.
"""

import re
from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path
from typing import Protocol, Self

from extraction import Extraction, Footnote

# A footnote anchor as extraction leaves it in the running text, with any
# whitespace the typesetting put before it.
ANCHOR = re.compile(r"\s*\[\^([^\]]+)\]")


class Manner(StrEnum):
    """How a stretch of the script is delivered."""

    BODY = "body"
    DIGRESSION = "digression"
    DESCRIPTION = "description"  # of a picture: nobody in the book is speaking


class Pause(StrEnum):
    """How an utterance follows the one before, when not by the usual gap."""

    SHORT = "short"  # the same paragraph: a line of dialogue and its "he said"
    LONG = "long"  # a change of scene


@dataclass
class Utterance:
    """A stretch of the script delivered in one manner and one language.

    ``lang`` is the language the words are in, a BCP 47 / ISO 639 code; the
    default is the language the lecture is held in. ``spoken_in`` is the
    language being spoken where the author has translated it: printed in
    English, said in Spanish. ``speaker`` is ``None`` for the narrator.
    ``direction`` says how to deliver the words, in plain language, and is
    never spoken itself. ``clip`` is a recording to play instead of having
    ``text`` read; it is settled just before reciting, and no script file
    holds one.
    """

    text: str
    manner: Manner = Manner.BODY
    lang: str = "en"
    speaker: str | None = None
    direction: str | None = None
    spoken_in: str | None = None
    pause: Pause | None = None
    clip: Path | None = None

    def part(self, text: str, *, first: bool, lang: str | None = None) -> Self:
        """A stretch split off this utterance, delivered the same way.

        Only the ``first`` part keeps ``pause``, which describes the gap
        before the whole.
        """
        return replace(self, text=text, lang=lang or self.lang, pause=self.pause if first else None)


@dataclass
class ScriptSection:
    """One section of the script, mirroring the extraction's sections.

    ``footnotes`` holds the notes not yet woven into the utterances; a
    finished script has none left.
    """

    title: str
    utterances: list[Utterance]
    footnotes: list[Footnote] = field(default_factory=list)


@dataclass
class Script:
    """The lecture script the TTS will eventually perform."""

    sections: list[ScriptSection]

    @classmethod
    def from_extraction(cls, extraction: Extraction) -> Self:
        """The unredacted starting point: one body utterance per paragraph."""
        return cls(
            sections=[
                ScriptSection(
                    title=section.title,
                    utterances=[
                        Utterance(text=paragraph)
                        for paragraph in section.text.split("\n\n")
                        if paragraph.strip()
                    ],
                    footnotes=list(section.footnotes),
                )
                for section in extraction.sections
            ]
        )


class Redactor(Protocol):
    """One redactional layer, reworking the whole script."""

    def redact(self, script: Script) -> Script: ...
