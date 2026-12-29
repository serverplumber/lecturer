"""``figures/``: where someone who can see works on the pictures.

Nothing here can say what a picture shows, so extraction lifts them out and
this lays them on a desk: each distinct picture once, and ``figures.toml``
with the sentences it appears in and room for what the listener should hear
instead. A person or a model fills it in, or drops a recording beside the
picture; code only checks which are still waiting. Pictures in sections that
won't be spoken are left off.

The answers are read back by :func:`speak_pictures`, at the last moment before
reciting. Scripts keep the marker, so answering a picture, or changing the
answer, never means redacting the book again.

Some publishers draw a scene break as a picture. Code suggests which those
are, by two signs that need no eyes, and writes the suggestion in the file
like any other answer, so a wrong one can be seen and changed. Every phase
goes through :func:`settle_figures`, and past it a break is a break however
it was found.

A picture is named by its own contents, so work done on it stays its own
when the book is extracted again, and entries are only ever added.
"""

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from itertools import islice
from pathlib import Path

import pymupdf
import tomlkit
from tomlkit.exceptions import TOMLKitError

from extraction import Extraction, Figure, Section
from redaction import Manner, Pause, Script, Utterance
from redaction.dialogue import DESCRIBER
from redaction.pictures import Answer

FIGURES = "figures"
INDEX = "figures.toml"
RECORDINGS = (".wav", ".flac", ".ogg", ".opus", ".mp3")

NOTHING_TO_SAY = "nothing to say in its place"

_CONTEXTS = 3
_REACH = 160  # characters of context either side of the picture
_MARKER = re.compile(r"\[figure ([0-9a-f]{8})\]")
# What an ebook puts in alt when nobody wrote a description.
_NO_ALT = re.compile(
    r"[\W\d_]*(illustration|image|img|picture|pic|photo(graph)?|figure|fig|drawing|cover|graphic"
    r"|decoration)?[\W\d_]*((jpe?g|png|gif|svg|webp)\W*)?"
    r"|\S+\.(jpe?g|png|gif|svg|webp)",
    re.IGNORECASE,
)
# What a picture nobody has answered leaves behind: "her name was , she said".
_STRANDED = re.compile(r"\s+(?=[,.;:!?…”’)])")  # noqa: RUF001
_OPENING, _CLOSING = " “‘\"'([", " ,.;:!?…”’\"')]"  # noqa: RUF001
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
  1a2b3c4d.wav (or .flac, .ogg, .opus, .mp3), which wins over the script.
  If several people say it, 1a2b3c4d.calvin.wav is used where calvin, as
  named in the cast, is speaking;
- leave script empty, if alt already says it well: the ebook's own
  description is read when there is nothing else;
- set scene_break = true if it is only an ornament dividing the text. Some
  are already marked, by a guess from their shape or how often they repeat:
  if one is a real picture, change it to false and give it a script;
- set leave_out = true if the listener misses nothing, as with a logo.

Words standing in a sentence are read by whoever is speaking. A picture
standing alone is described by another voice than the narrator's.

Transcribe what is printed before describing it. Where drafted_by names a
model, nobody has checked the script yet, and doubt is what the model wasn't
sure of: delete either line once it is settled. Entries are never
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
    """Lay out the pictures to be worked on, and act on those marked as breaks.

    The rest learn what is still open about them, for the review.
    """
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
    questions = {
        figure.ref: _open_question(entries[figure.ref], desk, figure.ref)
        for figure in figures
        if figure.ref not in breaks
    }
    settled = extraction.breaking_at(breaks)
    sections = [
        replace(
            section,
            marked=[
                replace(entry, open_question=questions.get(entry.ref, ""))
                if isinstance(entry, Figure)
                else entry
                for entry in section.marked
            ],
        )
        for section in settled.sections
    ]
    waiting = sum(question == NOTHING_TO_SAY for question in questions.values())
    return replace(settled, sections=sections), Figures(len(figures), len(breaks), waiting)


def speak_pictures(script: Script, directory: Path, *, describe: bool = True) -> Script:
    """The script with every picture's marker replaced by what is said there.

    ``describe`` is whether pictures standing alone are described. Words
    printed as pictures inside a sentence are part of the book, and are read
    either way.
    """
    desk = directory / FIGURES
    entries = _index(desk)
    sections = []
    for section in script.sections:
        utterances: list[Utterance] = []
        owed: Pause | None = Pause.SHORT  # the gap before something that went unsaid
        for utterance in section.utterances:
            parts = _spoken(utterance, entries, desk, describe=describe)
            if not parts:
                owed = _longer(owed, utterance.pause)
                if (found := _MARKER.search(utterance.text)) and _is_break(entries, found[1]):
                    owed = Pause.LONG
                continue
            pause = _longer(owed, parts[0].pause)
            utterances += [replace(parts[0], pause=pause), *parts[1:]]
            owed = Pause.SHORT
        sections.append(replace(section, utterances=utterances))
    return Script(sections=sections)


def _longer(one: Pause | None, other: Pause | None) -> Pause | None:
    return max(one, other, key=(Pause.SHORT, None, Pause.LONG).index)


def _spoken(utterance: Utterance, entries, desk: Path, *, describe: bool) -> list[Utterance]:
    """What is said for one utterance: itself, unless it holds a picture."""
    words, *rest = _MARKER.split(utterance.text)
    if not rest:
        return [utterance]
    described = utterance.manner is Manner.DESCRIPTION
    if described:
        if not describe:
            return []
        utterance = replace(utterance, speaker=DESCRIBER)
    parts: list[Utterance] = []

    def say(text: str, clip: Path | None = None) -> None:
        if clip is None and not any(char.isalnum() for char in text):
            return
        part = replace(utterance.part(text.strip(), first=not parts), clip=clip)
        parts.append(replace(part, pause=Pause.SHORT) if len(parts) else part)

    after_clip = stranded = False
    for ref, following in zip(rest[::2], rest[1::2], strict=True):
        script, clip = _answer(entries.get(ref, {}), desk, ref, None if described else utterance)
        if clip is not None:
            say((words.lstrip(_CLOSING) if after_clip else words).rstrip(_OPENING))
            say(script, clip)
            words, after_clip = "", True
        words += script if clip is None else ""
        stranded = stranded or (clip is None and not script)
        words += following
    if stranded:
        words = _STRANDED.sub("", " ".join(words.split()))
    say(words.lstrip(_CLOSING) if after_clip else words)
    return parts


def _answer(entry, desk: Path, ref: str, line: Utterance | None) -> tuple[str, Path | None]:
    """The words for a picture, and a recording of them, if there is one."""
    if entry.get("leave_out") or entry.get("scene_break") is True:
        return "", None
    alt = str(entry.get("alt", ""))
    written = " ".join(str(entry.get("script", "")).split())
    script = written or ("" if _NO_ALT.fullmatch(alt) else " ".join(alt.split()))
    names = [f"{ref}.{line.speaker}", ref] if line and line.speaker else [ref]
    return script, next(filter(None, (_recording(desk, name) for name in names)), None)


def _recording(desk: Path, name: str) -> Path | None:
    found = (desk / f"{name}{suffix}" for suffix in RECORDINGS)
    return next((path for path in found if path.exists()), None)


def _is_break(entries, ref: str) -> bool:
    return entries.get(ref, {}).get("scene_break") is True


def enter_answer(directory: Path, answer: Answer, model: str, *, alone: bool) -> bool:
    """Enter what a model wrote for one picture; whether there was still room for it.

    The file is read afresh each time, since a person may have it open.
    """
    desk = directory / FIGURES
    entries = _index(desk)
    entry = entries.get(answer.ref)
    if entry is None or _open_question(entry, desk, answer.ref) != NOTHING_TO_SAY:
        return False
    script = answer.script.strip()
    if answer.kind == "ornament":
        entry["scene_break" if alone else "leave_out"] = True
    elif answer.kind == "nothing":
        entry["leave_out"] = True
    elif script:
        # Lines are kept, for whoever records them. Read aloud, they run on.
        entry["script"] = tomlkit.string(script, multiline="\n" in script)
    else:
        return False
    entry["drafted_by"] = model
    if doubt := " ".join(answer.doubt.split()):
        entry["doubt"] = doubt
    partial = desk / f"{INDEX}.part"
    partial.write_text(tomlkit.dumps(entries))
    partial.rename(desk / INDEX)
    return True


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
    contexts.extend(islice(contexts_of(figure, sections), _CONTEXTS))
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


def contexts_of(figure: Figure, sections: list[Section], reach: int = _REACH) -> Iterator[str]:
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
            before = f"...{before[-reach:]}" if len(before) > reach else before
            after = f"{after[:reach]}..." if len(after) > reach else after
            yield f"{section.title}: {before}{marker}{after}"


def _open_question(entry, desk: Path, ref: str) -> str:
    """What a person should still settle about a picture, or nothing."""
    if doubt := str(entry.get("doubt", "")).strip():
        return f"the model wasn't sure: {doubt}"
    script, clip = _answer(entry, desk, ref, None)
    return "" if script or clip or entry.get("leave_out") else NOTHING_TO_SAY
