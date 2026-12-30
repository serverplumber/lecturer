"""Fiction: novels and stories, performed.

``book`` is a plain reading by one narrator, with no model involved.
``glossed`` says who speaks each line and how: a model labels numbered pieces
of the text and never handles the words (see ``redaction/dialogue/``). It
needs a cast, drafted by ``draft-cast``. What is still to come is planned in
``docs/planned/fiction.md``.

Two of the monograph's layers are missing on purpose, because they damage
fiction. Mending torn paragraphs joins an interrupted line ("You were—") to
the next speaker's reply, and citation dictation takes "Ruth, 4 Elm Street"
for scripture. Breath commas are left to the reciter that needs them.
"""

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from extraction import Extraction, Figure, SceneBreak
from kinds.base import KindError, Reading, Review, Variant
from redaction import (
    ANCHOR,
    Estimate,
    FootnoteWeaver,
    LanguageTagger,
    Manner,
    Pause,
    Provider,
    Redactor,
    Script,
    ScriptSection,
    Utterance,
)
from redaction.dialogue import CastError, Director, Findings, load_cast
from redaction.dialogue.cast import UNKNOWN
from redaction.usage import UsageRecord

BOOK = Variant("book")
GLOSSED = Variant("glossed", billed=True)
SOLO = Reading("solo", GLOSSED, ", narrated", "work out who is speaking")
CAST = Reading("cast", GLOSSED, ", read by a cast", "assign the cast")

# Pages that belong to the volume and not to the story. Matched against the
# whole title: a chapter can be called "The Index" or "Copyright Infringement".
# Dedications, epigraphs and forewords are the author's words, and are read.
_NOT_THE_STORY = re.compile(
    r"(front matter|cover|(half|series)[ -]?title|title)( page)?"
    r"|(table of )?contents|copyright( page| notice)?|colophon|imprint"
    r"|also (by|available)\b.*|(other|more) (books|novels|titles)\b.*"
    r"|(books|novels) by\b.*|by the same author"
    r"|(praise|acclaim|advance praise) for\b.*|praise"
    r"|about the (author|publisher|translator|type)s?|a note (on|about) the (type|author)"
    r"|acknowledge?ments?"
    r"|transcriber(['’]?s)? notes?"  # noqa: RUF001
    r"|(an )?(excerpt|extract|preview) (from|of|to)\b.*|newsletter\b.*",
    re.IGNORECASE,
)

_CONTEXT = 60  # characters either side of a picture, in the review


class Fiction:
    name = "fiction"
    variants: tuple[Variant, ...] = (BOOK, GLOSSED)
    readings: tuple[Reading, ...] = (Reading("book", BOOK, ", narrated"), SOLO, CAST)
    default = BOOK
    comment = (
        "Made with Lecturer (https://github.com/serverplumber/lecturer), an open-source "
        "pipeline that turns books into audiobooks."
    )

    def job(
        self,
        extraction: Extraction,
        directory: Path,
        variant: Variant,
        *,
        llm: Provider | None = None,
        tagger: Provider | None = None,
        elocution_dir: Path | None = None,
        skip: Callable[[str], bool] | None = None,
        log: Callable[[str], None] = lambda message: None,
    ) -> "FictionJob":
        if tagger is not None:
            raise KindError("--interpret is for monographs; fiction has no use for it")
        if not variant.billed:
            return FictionJob(extraction, variant, self.skip)
        if llm is None:
            raise ValueError(f"the {variant.name} variant needs a provider")
        unspoken = skip or self.skip
        titles = [section.title for section in extraction.sections if not unspoken(section.title)]
        if not titles:
            raise KindError("no section matches")
        try:
            casts = {title: load_cast(directory, title) for title in titles}
            # Work already paid for is used even in chapters not asked for now.
            casts |= {
                section.title: load_cast(directory, section.title)
                for section in extraction.sections
                if not self.skip(section.title)
            }
        except CastError as error:
            raise KindError(str(error)) from error
        if missing := [title for title in titles if casts[title] is None]:
            raise KindError(
                f"no cast yet for {missing[0]!r}"
                + (f" and {len(missing) - 1} more" if len(missing) > 1 else "")
                + ": run `lecturer draft-cast` first, and look over what it writes"
            )
        director = Director(
            provider=llm,
            casts=casts.get,
            wanted=lambda title: not unspoken(title),
            directory=directory,
            log=log,
        )
        return FictionJob(extraction, variant, self.skip, director)

    def perform(self, script: Script, reading: Reading, directory: Path) -> Script:
        """In a solo nobody but the narrator speaks. In a cast reading, someone
        telling their own story speaks their dialogue in the same voice."""
        sections = []
        for section in script.sections:
            narrators: set[str | None] = {UNKNOWN}
            if reading == CAST:
                cast = load_cast(directory, section.title)
                narrators |= {cast.narrator} if cast else set()
            utterances = [
                replace(utterance, speaker=None)
                if reading != CAST or utterance.speaker in narrators
                else utterance
                for utterance in section.utterances
            ]
            sections.append(replace(section, utterances=utterances))
        return Script(sections=sections)

    def skip(self, title: str) -> bool:
        return bool(_NOT_THE_STORY.fullmatch(title.strip()))


class FictionJob:
    tagger = None

    def __init__(
        self,
        extraction: Extraction,
        variant: Variant,
        skip: Callable[[str], bool],
        director: Director | None = None,
    ) -> None:
        self.variant = variant
        self._extraction = extraction
        self._skip = skip
        self._director = director
        self._unwoven = 0

    def stale(self) -> str | None:
        return None

    def pending(self) -> list[str]:
        scenes = self._director.pending(as_printed(self._extraction)) if self._director else 0
        return [f"gloss {scenes} scene(s)"] if scenes else []

    def estimate(self) -> Estimate:
        if self._director is None:
            raise ValueError(f"the {self.variant.name} variant costs nothing to estimate")
        return self._director.estimate(as_printed(self._extraction))

    def prepare(self) -> None:
        pass

    def redact(self) -> Script:
        """The book as printed, with its breaks as pauses and its notes in place.

        A novel's notes are the author's prose, so they are read, unlike a
        monograph's.
        """
        layers: list[Redactor] = [self._director] if self._director else []
        # Greek script in a novel is Modern Greek until shown otherwise.
        layers.append(LanguageTagger(relabel={"grc": "el"}, seam=Pause.SHORT))
        script = as_printed(self._extraction)
        for layer in layers:
            script = layer.redact(script)
        self._unwoven = sum(
            len(section.footnotes) for section in script.sections if not self._skip(section.title)
        )
        return script

    def review(self) -> Review:
        counts: Counter[str] = Counter()
        lines: dict[str, str] = {}
        for section in self._extraction.sections:
            if self._skip(section.title):
                continue
            for figure in section.figures:
                counts[figure.ref] += section.text.count(figure.marker)
                if figure.open_question and figure.ref not in lines:
                    lines[figure.ref] = (
                        f"{figure.ref}{figure.suffix}, first in {section.title}: "
                        f"{_context(section.text, figure.marker)} ({figure.open_question})"
                    )
        findings = []
        text = f"# Review: {self.variant.name}\n"
        if lines:
            findings.append(f"{len(lines)} picture(s) to settle")
            text += (
                "\n## Pictures to settle\n\n"
                "One with nothing to say in its place is a gap in the reading. Answer them "
                "in `figures/figures.toml`, or run `draft-figures`. The script needn't be "
                "redacted again afterwards: `recite` reads the answers itself.\n\n"
            )
            text += "".join(
                f"- {line}" + (f" ({counts[ref]} times)" if counts[ref] > 1 else "") + "\n"
                for ref, line in lines.items()
            )
        if self._unwoven:
            findings.append(f"{self._unwoven} note(s) with no place in the text")
            text += (
                "\n## Notes with no place in the text\n\n"
                "Nothing in the text points to these, so they are not read. "
                "They are in the `.unwoven.txt` files.\n"
            )
        if self._director is not None:
            for entries, finding, heading, explanation in _doubts(self._director.findings):
                if entries:
                    findings.append(f"{len(entries)} {finding}")
                    listed = "".join(f"- {entry}\n" for entry in entries)
                    text += f"\n## {heading}\n\n{explanation}\n\n{listed}"
        return Review(text if findings else f"{text}\nNothing to review.\n", findings)

    def summary(self, script: Script) -> str:
        breaks = sum(u.pause is Pause.LONG for s in script.sections for u in s.utterances)
        notes = sum(len(section.footnotes) for section in self._extraction.sections)
        left = sum(len(section.footnotes) for section in script.sections)
        done = f"{breaks} scene breaks, {notes - left} notes read in place"
        if self._director is not None:
            done += (
                f", {self._director.lines} lines given to a speaker, "
                f"{self._director.directed} with a note on delivery"
            )
        return done

    def usage(self) -> UsageRecord | None:
        return self._director.usage() if self._director else None


def as_printed(extraction: Extraction) -> Script:
    """The book as one narrator reads it, which is also what a model is shown."""
    return FootnoteWeaver().redact(_with_breaks(extraction))


def _doubts(findings: Findings) -> list[tuple[list[str], str, str, str]]:
    """What the gloss left for a person: entries, count, heading, explanation."""
    return [
        (
            findings.waiting,
            "chapter(s) not wholly glossed",
            "Not glossed yet",
            "The narrator reads these scenes plainly. Run `redact --llm` for them.",
        ),
        (
            findings.failed,
            "scene(s) with no usable answer",
            "No usable answer",
            "The model's answer couldn't be read. The next run asks, and pays, again.",
        ),
        (
            findings.unknown,
            "line(s) whose speaker is unknown",
            "Speaker unknown",
            "The model couldn't tell who says these. Set `speaker=` in the script beside this.",
        ),
        (
            findings.strangers,
            "line(s) by someone not in the cast",
            "Speakers not in the cast",
            "Add them to the cast, or add the name as an alias of someone in it, "
            "and run `redact --llm` again. It costs nothing.",
        ),
        (
            findings.unlabelled,
            "quoted line(s) the model left out",
            "Left out by the model",
            "The narrator reads these. Some may be right: a title or a sign is quoted too.",
        ),
        (
            findings.unreadable,
            "label(s) that couldn't be read",
            "Labels that couldn't be read",
            "These are in `gloss_cache.json`, where they can be corrected.",
        ),
    ]


def _with_breaks(extraction: Extraction) -> Script:
    """One utterance per paragraph, with breaks as pauses and pictures marked.

    A picture inside a sentence is words the author meant to be read there, so
    its marker stays in the text. One standing alone is described, by somebody
    other than the narrator, so it is an utterance of its own. What either
    says is only looked up when the script is recited.

    A paragraph with no words is dropped: it has nothing to say, and a reciter
    may stumble on bare punctuation. A break before it still counts.
    """
    script = Script.from_extraction(extraction)
    sections = []
    for section, spoken in zip(extraction.sections, script.sections, strict=True):
        breaks = {entry.marker for entry in section.marked if isinstance(entry, SceneBreak)}
        pictures = [entry.marker for entry in section.marked if isinstance(entry, Figure)]
        utterances: list[Utterance] = []
        broken = False
        for utterance in spoken.utterances:
            if utterance.text.strip() in breaks:
                broken = True
                continue
            text = utterance.text
            if not ANCHOR.search(text) and not any(char.isalnum() for char in text):
                continue
            pause = Pause.LONG if broken and utterances else None
            broken = False
            if alone := _only_pictures(text, pictures):
                shown = [Utterance(marker, Manner.DESCRIPTION) for marker in alone]
                utterances += [replace(shown[0], pause=pause), *shown[1:]]
                continue
            utterances.append(replace(utterance, text=text, pause=pause))
        sections.append(ScriptSection(spoken.title, utterances, spoken.footnotes))
    return Script(sections=sections)


def _only_pictures(text: str, markers: list[str]) -> list[str]:
    """The markers a paragraph is made of, or nothing if it holds anything else."""
    found = sorted((marker for marker in markers if marker in text), key=text.index)
    for marker in found:
        text = text.replace(marker, "")
    return found if not text.strip() else []


def _context(text: str, marker: str) -> str:
    paragraph = next(p for p in text.split("\n\n") if marker in p)
    before, _, after = paragraph.partition(marker)
    start = "..." if len(before) > _CONTEXT else ""
    end = "..." if len(after) > _CONTEXT else ""
    return f"{start}{before[-_CONTEXT:]}{marker}{after[:_CONTEXT]}{end}"
