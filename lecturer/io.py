"""The ``redactions/<variant>/`` file-tree format: the interface between
redaction and recitation, read and written as plain text so a human can
inspect or hand-edit it between phases.
"""

import re
from collections.abc import Sequence
from pathlib import Path

from extraction import Extraction, Marked
from kinds import Review
from lecturer.workdir import section_stem
from redaction import Manner, Pause, Script, ScriptSection, Utterance

_TAG = re.compile(r"^\[(\w[^\[\]]*)\]$")
_ATTRIBUTES = ("speaker", "lang", "spoken_in", "pause")
_DIRECTION = "direction:"


class ScriptError(ValueError):
    """A redactions file, most likely hand-edited, that can't be read back."""


def write_sections(extraction: Extraction, directory: Path) -> Path:
    """Write each section to ``sections/NN_title.txt``, and what it marks beside it."""
    sections_dir = directory / "sections"
    sections_dir.mkdir(exist_ok=True)
    for index, section in enumerate(extraction.sections, start=1):
        stem = section_stem(index, section.title)
        (sections_dir / f"{stem}.txt").write_text(section.text + "\n")
        if section.footnotes:
            (sections_dir / f"{stem}.footnotes.txt").write_text(_table(section.footnotes))
        if section.breaks:
            (sections_dir / f"{stem}.breaks.txt").write_text(_table(section.breaks))
    return sections_dir


def _table(entries: Sequence[Marked]) -> str:
    """One line per entry: its marker, then what the document printed there."""
    return "".join(f"{entry.marker}: {entry.text}".rstrip() + "\n" for entry in entries)


def write_redactions(script: Script, directory: Path, variant: str) -> Path:
    """Write each redacted section to ``redactions/<variant>/NN_title.txt``.

    Weaving variants fork the tree, mirroring ``audio/``. Each file opens
    with a ``[section] title`` header so later phases can read the script
    back; utterances follow, separated by blank lines, each under a tag line
    (see :func:`_render`). Notes no layer wove in are kept next door in
    ``.unwoven.txt`` files.
    """
    redactions_dir = directory / "redactions" / variant
    redactions_dir.mkdir(parents=True, exist_ok=True)
    for index, section in enumerate(script.sections, start=1):
        stem = section_stem(index, section.title)
        rendered = "\n\n".join(_render(utterance) for utterance in section.utterances)
        (redactions_dir / f"{stem}.txt").write_text(f"[section] {section.title}\n\n{rendered}\n")
        if section.footnotes:
            (redactions_dir / f"{stem}.unwoven.txt").write_text(_table(section.footnotes))
    return redactions_dir


def write_review(review: Review, directory: Path, variant: str) -> Path:
    """Write ``redactions/<variant>/review.md``, the "look here" list.

    What belongs in it is the kind of text's own business. Named ``.md``, not
    ``.txt``, so ``read_redactions``'s glob never mistakes it for a section.
    Overwritten by every completed run, even to "nothing to review", and only
    by those, so it always describes the scripts beside it.
    """
    review_path = directory / "redactions" / variant / "review.md"
    review_path.write_text(review.text)
    return review_path


def read_redactions(directory: Path, variant: str) -> Script | None:
    """Read a redacted script back from ``redactions/<variant>/``.

    The inverse of :func:`write_redactions` — this file tree is the
    interface between the redaction and recitation phases. Returns
    ``None`` when the variant has not been redacted yet, and raises
    :class:`ScriptError` on a tag it can't read, rather than leave the words
    under it unspoken.
    """
    redactions_dir = directory / "redactions" / variant
    files = sorted(
        path for path in redactions_dir.glob("*.txt") if not path.name.endswith(".unwoven.txt")
    )
    if not files:
        return None
    sections = []
    for path in files:
        blocks = path.read_text().split("\n\n")
        if blocks[0].startswith("[section]"):
            title = blocks[0].removeprefix("[section]").strip()
        else:
            title = path.stem  # pre-header files: slugified but serviceable
        utterances = []
        for block in blocks[1:]:
            try:
                utterance = _parse(block)
            except ScriptError as error:
                raise ScriptError(f"{path}: {error}") from error
            if utterance is not None:
                utterances.append(utterance)
        sections.append(ScriptSection(title=title, utterances=utterances))
    return Script(sections=sections)


def _render(utterance: Utterance) -> str:
    """One utterance as a block: its tag, its direction if any, its words.

    The tag names the manner and whatever isn't the default: ``[body]``,
    ``[body speaker=girl lang=es]``. A direction is free text, so it gets the
    line below rather than a place in the tag.
    """
    attributes = {
        "speaker": utterance.speaker,
        "lang": utterance.lang if utterance.lang != "en" else None,
        "spoken_in": utterance.spoken_in,
        "pause": utterance.pause,
    }
    tag = "".join(f" {name}={value}" for name, value in attributes.items() if value)
    lines = [f"[{utterance.manner}{tag}]"]
    direction = " ".join((utterance.direction or "").split())
    # An empty direction line keeps words that happen to start the same way
    # from being read back as one.
    if direction or utterance.text.startswith(_DIRECTION):
        lines.append(f"{_DIRECTION} {direction}".rstrip())
    return "\n".join([*lines, utterance.text])


def _parse(block: str) -> Utterance | None:
    """The inverse of :func:`_render`; ``None`` for a block with no tag or no words.

    People edit these files, so attributes may come in any order.
    """
    tag, _, text = block.partition("\n")
    tag = tag.strip()
    if not tag.startswith("["):
        return None
    match = _TAG.match(tag)
    if match is None:
        raise ScriptError(f"can't read the tag {tag}")
    manner, *pairs = match.group(1).split()
    attributes: dict[str, str] = {}
    for pair in pairs:
        name, _, value = pair.partition("=")
        if name not in _ATTRIBUTES or not value or name in attributes:
            raise ScriptError(f"can't read {pair!r} in the tag {tag}")
        attributes[name] = value
    direction = None
    if text.startswith(_DIRECTION):
        line, _, text = text.partition("\n")
        direction = line.removeprefix(_DIRECTION).strip() or None
    if not text.strip():
        return None
    try:
        return Utterance(
            text=text.strip(),
            manner=Manner(manner),
            lang=attributes.get("lang", "en"),
            speaker=attributes.get("speaker"),
            direction=direction,
            spoken_in=attributes.get("spoken_in"),
            pause=Pause(attributes["pause"]) if "pause" in attributes else None,
        )
    except ValueError as error:
        raise ScriptError(f"{error} in the tag {tag}") from error
