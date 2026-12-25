"""``figures/``: where someone who can see works on the pictures.

Nothing here can say what a picture shows, so extraction lifts them out and
this lays them on a desk: each distinct picture once, and ``figures.toml``
with the sentences it appears in and room for what the listener should hear
instead. A person or a model fills it in, or drops a recording beside the
picture; code only checks which are still waiting. Pictures in sections that
won't be spoken are left off.

Some publishers draw a scene break as a picture. Code suggests which those
are, by two signs that need no eyes, and writes the suggestion in the file
like any other answer, so a wrong one can be seen and changed. Every phase
goes through :func:`settle_figures`, and past it a break is a break however
it was found.

A picture is named by its own contents, so work done on it stays its own
when the book is extracted again, and entries are only ever added.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from itertools import islice
from pathlib import Path

import pymupdf
import tomlkit
from tomlkit.exceptions import TOMLKitError

from extraction import Extraction, Figure, Section

FIGURES = "figures"
INDEX = "figures.toml"
RECORDINGS = (".wav", ".flac", ".ogg", ".opus", ".mp3")

_CONTEXTS = 3
_REACH = 160  # characters of context either side of the picture
# The drawn rules seen are 28 to 125 times as wide as tall; a line of words
# set as a picture is under 20.
_RULE_RATIO = 25

_INSTRUCTIONS = """\
Each picture below is missing from the audio. The listener can't see it, so
decide what they should hear in its place, reading the context first: the
picture stands where its [figure ...] marker does, often in mid-sentence.

Do one of these for each:
- write the words in script, to be spoken exactly there;
- save a recording beside the picture under the same name, such as
  1a2b3c4d.wav (or .flac, .ogg, .opus, .mp3), which wins over the script;
- set scene_break = true if it is only an ornament dividing the text. Some
  are already marked, by a guess from their shape or how often they repeat:
  if one is a real picture, change it to false and give it a script;
- set leave_out = true if the listener misses nothing, as with a logo.

Transcribe what is printed before describing it. Entries are never
overwritten: running extract again only adds pictures that are new."""


class FiguresError(ValueError):
    """A figures.toml, most likely hand-edited, that can't be read back."""


@dataclass
class Figures:
    """How the pictures stand: all of them, those that are breaks, those unanswered."""

    total: int = 0
    breaks: int = 0
    waiting: int = 0


def settle_figures(
    extraction: Extraction, directory: Path, skip: Callable[[str], bool]
) -> tuple[Extraction, Figures]:
    """Lay out the pictures to be worked on, and act on those marked as breaks."""
    spoken = [section for section in extraction.sections if not skip(section.title)]
    figures = Extraction(sections=spoken).figures
    if not figures:
        return extraction, Figures()
    desk = directory / FIGURES
    desk.mkdir(exist_ok=True)
    entries = _index(desk)
    added = False
    for figure in figures:
        picture = desk / f"{figure.ref}{figure.suffix}"
        if not picture.exists():
            picture.write_bytes(figure.image)
        if figure.ref not in entries:
            entries[figure.ref] = _entry(figure, spoken)
            added = True
    if added:
        (desk / INDEX).write_text(tomlkit.dumps(entries))
    breaks = {figure.ref for figure in figures if entries[figure.ref].get("scene_break") is True}
    waiting = [
        figure
        for figure in figures
        if figure.ref not in breaks and not _answered(entries[figure.ref], desk, figure.ref)
    ]
    return extraction.breaking_at(breaks), Figures(len(figures), len(breaks), len(waiting))


def _index(desk: Path) -> tomlkit.TOMLDocument:
    path = desk / INDEX
    if path.exists():
        try:
            entries = tomlkit.parse(path.read_text())
        except TOMLKitError as error:
            raise FiguresError(f"{path}: {error}") from error
        for name, entry in entries.items():
            if not isinstance(entry, dict):
                raise FiguresError(f"{path}: {name} stands outside any picture's entry")
        return entries
    entries = tomlkit.document()
    for line in _INSTRUCTIONS.splitlines():
        entries.add(tomlkit.comment(line) if line else tomlkit.nl())
    return entries


def _entry(figure: Figure, sections: list[Section]):
    contexts = tomlkit.array().multiline(True)
    contexts.extend(islice(_contexts(figure, sections), _CONTEXTS))
    entry = tomlkit.table()
    entry["image"] = f"{figure.ref}{figure.suffix}"
    entry["appears"] = sum(section.text.count(figure.marker) for section in sections)
    if figure.alt:
        entry["alt"] = figure.alt
    entry["context"] = contexts
    if reason := _looks_like_break(figure, sections):
        suggestion = tomlkit.item(True)
        suggestion.comment(f"suggested: {reason}")
        entry["scene_break"] = suggestion
    entry["script"] = ""
    return entry


def _looks_like_break(figure: Figure, sections: list[Section]) -> str | None:
    """Why a picture seems to be only a divider, if it does.

    Either it is a line, or the same picture keeps turning up alone between
    paragraphs, which a picture with something to say has no reason to do.
    One that ever stands inside a sentence is neither. A flourish used once
    passes unnoticed, and waits with the rest for someone to look at it.
    """
    between = 0
    for section in sections:
        paragraphs = section.text.split("\n\n")
        for i, paragraph in enumerate(paragraphs):
            if figure.marker not in paragraph:
                continue
            if paragraph != figure.marker:
                return None
            around = [*paragraphs[max(i - 1, 0) : i], *paragraphs[i + 1 : i + 2]]
            between += len(around) == 2 and not any(p.startswith("[figure ") for p in around)
    try:
        picture = pymupdf.Pixmap(figure.image)
    except (pymupdf.mupdf.FzErrorBase, ValueError):  # a format it can't open, or damaged
        pass
    else:
        if picture.width >= _RULE_RATIO * picture.height:
            return f"a line, {picture.width} by {picture.height} pixels"
    return f"alone between paragraphs {between} times" if between > 1 else None


def _contexts(figure: Figure, sections: list[Section]) -> Iterator[str]:
    """The text around each appearance, or the paragraphs either side of a picture alone."""
    for section in sections:
        paragraphs = section.text.split("\n\n")
        for i, paragraph in enumerate(paragraphs):
            before, marker, after = paragraph.partition(figure.marker)
            if not marker:
                continue
            if not before.strip() and not after.strip():
                before = f"{paragraphs[i - 1]} / " if i else ""
                after = f" / {paragraphs[i + 1]}" if i + 1 < len(paragraphs) else ""
            before = f"...{before[-_REACH:]}" if len(before) > _REACH else before
            after = f"{after[:_REACH]}..." if len(after) > _REACH else after
            yield f"{section.title}: {before}{marker}{after}"


def _answered(entry, desk: Path, ref: str) -> bool:
    return bool(
        str(entry.get("script", "")).strip()
        or entry.get("leave_out")
        or any((desk / f"{ref}{suffix}").exists() for suffix in RECORDINGS)
    )
