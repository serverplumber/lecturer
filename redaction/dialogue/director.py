"""Work out who speaks each line and how, one scene at a time.

The model is shown a scene cut into numbered pieces and sends back labels for
the numbers, never any of the words. So it can't change the author's text,
and there is nothing to check it against: the script is built from our own
pieces. What it can get wrong is a label, and anything it leaves out, or
names that nobody in the cast answers to, goes to the narrator and into the
review.

Answers are cached per scene in ``gloss_cache.json``, keyed by the model
family and the scene's own words. Editing the cast doesn't pay for them again.
"""

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from itertools import pairwise
from pathlib import Path

from pydantic import BaseModel

from redaction.base import Manner, Pause, Script, ScriptSection, Utterance
from redaction.dialogue.cast import NARRATOR, UNKNOWN, Cast
from redaction.dialogue.pieces import Piece, cut, quotation_marks
from redaction.estimate import ChapterEstimate, Estimate, price_tokens
from redaction.ledger import Ledger
from redaction.providers import (
    MAX_OUTPUT_TOKENS,
    AnthropicProvider,
    Provider,
    family_label,
)
from redaction.usage import UsageRecord, load_usage, new_record

# A longer scene is asked about in parts, so that the answer always fits.
_MAX_PIECES = 250
# With more scenes than this, the most they could cost is too far off to help.
_FEW = 3

_SYSTEM = """\
You are directing an audiobook of a work of fiction. You are given notes on the \
story and its characters, then a chapter cut into numbered pieces: [12] before a \
piece is its number. Speech and narration are separate pieces wherever quotation \
marks separate them. Label the pieces you are asked about.

Write one line per label, and nothing else:

12 girl
13 american lang=es
14 waitress spoken_in=es
15 girl : she has stopped arguing, and is only being polite

- First the piece number, then the id of whoever says it, exactly as listed. Use \
"unknown" when the text does not settle it. Do not guess.
- Label every piece of speech. Pieces of narration need no line: they are read by the \
narrator. A quoted title, a word in scare quotes or a quoted sign is narration unless \
somebody says it aloud; label it "narrator".
- Where the book does not mark speech with quotation marks, label each piece that is \
mostly somebody speaking.
- lang= is the language the words are printed in, as an ISO code, only when the whole \
piece is not in the book's own language.
- spoken_in= is the language being spoken, only where the author has printed it in \
translation: the words are English on the page, but the character is speaking Spanish.
- [figure 1a2b3c4d] stands for words the book prints as a picture. Label the piece \
as you would if you could read them.
- After " : " you may add a note on delivery, as a director would tell the actor: \
what the character wants or is hiding at that moment, read from the whole scene. Keep \
it under fifteen words.

Most lines get no note. Give one only where a good actor reading the line plainly \
would get it wrong: where the words say one thing and mean another. The author left \
the adverbs out on purpose. If the text already says how the line is said ("she \
whispered"), a note is still useful only if the words come before that is known.\
"""

_LINE = re.compile(r"\s*(\d+)\s+([\w-]+)((?:\s+(?:lang|spoken_in)=[\w-]+)*)\s*(?::\s*(.*))?")
_I_SAID = re.compile(r"\s*I (said|asked|answered)\b")
_CODE = re.compile(r"[a-z]{2,3}(-[A-Za-z0-9]+)*")


class Labels(BaseModel):
    labels: str


@dataclass(frozen=True)
class Label:
    speaker: str
    lang: str | None = None
    spoken_in: str | None = None
    direction: str | None = None


@dataclass
class _Numbered:
    """One piece, and the utterance it was cut from."""

    piece: Piece
    utterance: int


@dataclass
class _Scene:
    first: int  # the chapter number of its first piece
    pieces: list[_Numbered]
    key: str

    @property
    def last(self) -> int:
        return self.first + len(self.pieces) - 1


@dataclass
class _Chapter:
    section: ScriptSection
    index: int
    scenes: list[_Scene]


@dataclass
class Findings:
    """What a person should look at. Each entry says where, then what."""

    unknown: list[str] = field(default_factory=list)
    strangers: list[str] = field(default_factory=list)
    unlabelled: list[str] = field(default_factory=list)
    unreadable: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    waiting: list[str] = field(default_factory=list)  # chapters not wholly glossed


class Director:
    """``wanted`` says which chapters may be billed; the rest use what is cached."""

    def __init__(
        self,
        provider: Provider,
        casts: Callable[[str], Cast | None],
        wanted: Callable[[str], bool],
        directory: Path,
        log: Callable[[str], None] = lambda message: None,
    ) -> None:
        self.provider = provider
        self.findings = Findings()
        self.calls = 0
        self.lines = 0
        self.directed = 0
        self._casts = casts
        self._wanted = wanted
        self._directory = directory
        self._path = directory / "gloss_cache.json"
        self._cache: dict[str, dict] = (
            json.loads(self._path.read_text()) if self._path.exists() else {}
        )
        self._log = log
        self._baseline = self._counters()

    def redact(self, script: Script) -> Script:
        self.findings = Findings()
        self.lines = self.directed = 0
        chapters = {chapter.index: chapter for chapter in self._chapters(script)}
        return Script(
            sections=[
                self._perform(chapters[index]) if index in chapters else section
                for index, section in enumerate(script.sections)
            ]
        )

    def pending(self, script: Script) -> int:
        """How many scenes would be sent to the model."""
        return sum(len(self._unpaid(chapter)) for chapter in self._chapters(script))

    def estimate(self, script: Script) -> Estimate:
        """What :meth:`redact` would cost, using only free token counts."""
        provider = self.provider
        if not isinstance(provider, AnthropicProvider):
            raise ValueError("only Anthropic counts tokens for free")
        chapters, plain, written, read, scenes = [], 0, 0, 0, 0
        for chapter in self._chapters(script):
            unpaid = self._unpaid(chapter)
            if not unpaid:
                continue
            context, request = self._ask_about(chapter, unpaid[0], len(unpaid) > 1)
            whole = provider.count_input_tokens(_SYSTEM, request, Labels, context=context)
            scenes += len(unpaid)
            entry = ChapterEstimate(title=chapter.section.title, paragraphs=len(unpaid))
            if context is None:
                entry.base_tokens = whole
            else:
                each = provider.count_input_tokens(None, request, Labels)
                entry.cached_prefix_tokens = max(whole - each, 0)
                entry.base_tokens = each * len(unpaid)
                written += entry.cached_prefix_tokens
                read += entry.cached_prefix_tokens * (len(unpaid) - 1)
            plain += entry.base_tokens
            chapters.append(entry)
        output, basis, caveats = self._expected_output(scenes)
        return Estimate(
            provider_label=provider.label,
            model=provider.model,
            remaining_paragraphs=scenes,
            unit="scene",
            total_input_tokens=plain + written + read,
            chapters=chapters,
            input_dollars=price_tokens(
                provider.model,
                input_tokens=plain,
                cache_creation_tokens=written,
                cache_read_tokens=read,
            ),
            output_dollars=output,
            output_basis=basis,
            caveats=caveats,
        )

    def usage(self) -> UsageRecord | None:
        if not self.calls:
            return None
        spent = {name: now - self._baseline[name] for name, now in self._counters().items()}
        return new_record(provider_label=self.provider.label, calls=self.calls, **spent)

    def _counters(self) -> dict[str, int]:
        return {
            name: getattr(self.provider, name, 0)
            for name in (
                "input_tokens",
                "output_tokens",
                "truncated",
                "cache_creation_input_tokens",
                "cache_read_input_tokens",
            )
        }

    def _expected_output(self, scenes: int) -> tuple[float | None, str | None, list[str]]:
        """Dollars, what they are based on, and anything to add."""
        provider = self.provider
        assert isinstance(provider, AnthropicProvider)
        past = [
            record
            for record in load_usage(self._directory / "gloss_usage.jsonl")
            if family_label(record.provider_label) == family_label(provider.label)
        ]
        calls = sum(record.calls - record.truncated for record in past)
        if calls:
            each = sum(record.output_tokens for record in past) / calls
            return (
                price_tokens(provider.model, output_tokens=round(each * scenes)),
                f"{calls} scene{'s' if calls != 1 else ''} of this book already done",
                [],
            )
        if usual := Ledger().usual_output(provider.label, Labels.__name__):
            each, calls = usual
            return (
                price_tokens(provider.model, output_tokens=round(each * scenes)),
                f"{calls} scene{'s' if calls != 1 else ''} of other books",
                [],
            )
        most = price_tokens(provider.model, output_tokens=MAX_OUTPUT_TOKENS * scenes)
        if most is None or not scenes:
            return None, None, []
        if scenes > _FEW:
            advice = "Gloss one chapter first, with --sections, and the rest can be priced from it."
            return None, None, [advice]
        return None, None, [f"The answers can't cost more than ${most:.2f}, and should cost less."]

    def _chapters(self, script: Script) -> list[_Chapter]:
        """The chapters with a cast, each cut into numbered scenes."""
        mark = quotation_marks(script)
        chapters = []
        for index, section in enumerate(script.sections):
            if self._casts(section.title) is None:
                continue
            numbered = [
                _Numbered(piece, at)
                for at, utterance in enumerate(section.utterances)
                if utterance.manner is not Manner.DESCRIPTION  # not the author's words
                for piece in cut(utterance.text, mark)
            ]
            scenes = [
                scene
                for scene in self._scenes(section, numbered)
                # With quotation marks to go by, a scene without any is all narration.
                if mark is None or any(entry.piece.quoted for entry in scene.pieces)
            ]
            chapters.append(_Chapter(section, index, scenes))
        return chapters

    def _scenes(self, section: ScriptSection, numbered: list[_Numbered]) -> list[_Scene]:
        starts = [0]
        for number in range(1, len(numbered)):
            at = numbered[number].utterance
            if at == numbered[number - 1].utterance:
                continue
            # Counting any picture passed over on the way, which may hold the break.
            passed = section.utterances[numbered[number - 1].utterance + 1 : at + 1]
            broken = any(utterance.pause is Pause.LONG for utterance in passed)
            if broken or number - starts[-1] >= _MAX_PIECES:
                starts.append(number)
        scenes = []
        for start, end in zip(starts, [*starts[1:], len(numbered)], strict=True):
            pieces = numbered[start:end]
            words = [entry.piece.text for entry in pieces]
            payload = json.dumps([family_label(self.provider.label), "dialogue", words])
            key = hashlib.sha256(payload.encode()).hexdigest()
            scenes.append(_Scene(start + 1, pieces, key))
        return scenes

    def _unpaid(self, chapter: _Chapter) -> list[_Scene]:
        if not self._wanted(chapter.section.title):
            return []
        return [scene for scene in chapter.scenes if scene.key not in self._cache]

    def _ask_about(self, chapter: _Chapter, scene: _Scene, several: bool) -> tuple[str | None, str]:
        """The shared context, if it is worth caching, and the request."""
        cast = self._casts(chapter.section.title)
        assert cast is not None
        title = chapter.section.title
        text = _numbered_text(chapter.section, chapter.scenes, scene if not several else None)
        context = f"{cast.described()}\n\nThe chapter, {title!r}:\n\n{text}"
        request = f"Label pieces {scene.first} to {scene.last}."
        return (context, request) if several else (None, f"{context}\n\n{request}")

    def _perform(self, chapter: _Chapter) -> ScriptSection:
        section = chapter.section
        unpaid = self._unpaid(chapter)
        if unpaid:
            self._log(f"glossing '{section.title}': {len(unpaid)} scene(s)")
        for scene in unpaid:
            context, request = self._ask_about(chapter, scene, len(unpaid) > 1)
            self.calls += 1
            answer = self.provider.ask(_SYSTEM, request, Labels, context=context)
            if answer is None:
                self.findings.failed.append(f"{section.title}, pieces {scene.first}-{scene.last}")
                continue
            self._cache[scene.key] = {
                "section": section.title,
                "first": scene.first,
                "labels": answer.labels.splitlines(),
            }
            self._save()
        waiting = sum(scene.key not in self._cache for scene in chapter.scenes)
        if waiting:
            self.findings.waiting.append(
                f"{section.title}: {waiting} of {len(chapter.scenes)} scene(s)"
            )
        labels: dict[int, Label] = {}
        numbered: dict[int, _Numbered] = {}
        for scene in chapter.scenes:
            numbered |= {scene.first + at: entry for at, entry in enumerate(scene.pieces)}
            if scene.key in self._cache:
                labels |= self._read(section.title, scene)
        return replace(section, utterances=_assemble(section.utterances, numbered, labels))

    def _read(self, title: str, scene: _Scene) -> dict[int, Label]:
        """The cached labels for a scene, with anything doubtful noted for review."""
        cast = self._casts(title)
        assert cast is not None
        entry = self._cache[scene.key]
        # The chapter may have been renumbered since, by an earlier scene changing.
        shift = scene.first - entry["first"]
        labels: dict[int, Label] = {}
        for line in entry["labels"]:
            if not line.strip():
                continue
            parsed = _parse(line)
            number = parsed[0] + shift if parsed else 0
            if parsed is None or not scene.first <= number <= scene.last or number in labels:
                self.findings.unreadable.append(f"{title}: {line.strip()}")
                continue
            label = parsed[1]
            where = f"{title}: {_snippet(scene.pieces[number - scene.first].piece.text)}"
            if label.speaker == UNKNOWN:
                self.findings.unknown.append(where)
            elif label.speaker != NARRATOR:
                known = cast.resolve(label.speaker)
                if known is None:
                    self.findings.strangers.append(f"{label.speaker}, in {where}")
                    known = UNKNOWN
                label = replace(label, speaker=known)
            labels[number] = label
        _settle(scene, labels, cast.narrator)
        for at, piece in enumerate(scene.pieces):
            if piece.piece.quoted and scene.first + at not in labels:
                self.findings.unlabelled.append(f"{title}: {_snippet(piece.piece.text)}")
        self.lines += sum(label.speaker != NARRATOR for label in labels.values())
        self.directed += sum(label.direction is not None for label in labels.values())
        return labels

    def _save(self) -> None:
        partial = self._path.with_suffix(".json.part")
        partial.write_text(json.dumps(self._cache, ensure_ascii=False, indent=1))
        partial.rename(self._path)


def _settle(scene: _Scene, labels: dict[int, Label], narrator: str | None) -> None:
    """Give speech left without a label the one that was plainly meant for it.

    The model sometimes counts one too far and gives Bill the words "Bill
    said." instead of his line. In a book with quotation marks nobody but the
    narrator says those, so the label moves back. With no label nearby, "I
    said" still names whoever is telling the story.
    """
    for at, (entry, after) in enumerate(pairwise(scene.pieces)):
        number = scene.first + at
        if not entry.piece.quoted or number in labels:
            continue
        if after.piece.quoted or after.utterance != entry.utterance:
            continue
        misplaced = labels.get(number + 1)
        if misplaced is not None and misplaced.speaker != NARRATOR:
            labels[number] = labels.pop(number + 1)
        elif narrator and _I_SAID.match(after.piece.text):
            labels[number] = Label(narrator)


def _numbered_text(section: ScriptSection, scenes: list[_Scene], only: _Scene | None) -> str:
    """The chapter with its pieces numbered, except where nobody speaks.

    With ``only``, just that scene is numbered and the rest is there to read.
    """
    starts: dict[int, list[tuple[int, str]]] = {}
    for scene in scenes:
        if only is not None and scene is not only:
            continue
        for number, entry in enumerate(scene.pieces, start=scene.first):
            starts.setdefault(entry.utterance, []).append((number, entry.piece.text))
    paragraphs = []
    broken = False
    for at, utterance in enumerate(section.utterances):
        broken = broken or utterance.pause is Pause.LONG
        if utterance.manner is Manner.DESCRIPTION:
            continue
        text = utterance.text
        if at in starts:
            text = " ".join(f"[{number}] {words.strip()}" for number, words in starts[at])
        paragraphs.append(f"* * *\n\n{text}" if broken else text)
        broken = False
    return "\n\n".join(paragraphs)


def _parse(line: str) -> tuple[int, Label] | None:
    match = _LINE.fullmatch(line.strip())
    if match is None:
        return None
    number, speaker, pairs, direction = match.groups()
    codes = dict(pair.split("=", 1) for pair in pairs.split())
    if not all(_CODE.fullmatch(code) for code in codes.values()):
        return None
    note = (direction or "").strip() or None
    return int(number), Label(speaker, codes.get("lang"), codes.get("spoken_in"), note)


def _assemble(
    utterances: list[Utterance], numbered: dict[int, _Numbered], labels: dict[int, Label]
) -> list[Utterance]:
    """The script, in our own words, with the labels applied.

    Neighbours in a paragraph that would be delivered alike are joined again,
    so a word in scare quotes doesn't chop its sentence in three.
    """
    pieces: dict[int, list[tuple[str, Label]]] = {}
    for number in sorted(numbered):
        entry = numbered[number]
        label = labels.get(number, Label(NARRATOR))
        row = pieces.setdefault(entry.utterance, [])
        if row and row[-1][1] == label:
            row[-1] = (row[-1][0] + entry.piece.text, label)
        else:
            row.append((entry.piece.text, label))
    result = []
    for at, utterance in enumerate(utterances):
        if at not in pieces:
            result.append(utterance)
            continue
        for index, (text, label) in enumerate(pieces[at]):
            part = utterance.part(text.strip(), first=index == 0, lang=label.lang)
            result.append(
                replace(
                    part,
                    speaker=None if label.speaker == NARRATOR else label.speaker,
                    spoken_in=label.spoken_in,
                    direction=label.direction,
                    pause=part.pause if index == 0 else Pause.SHORT,
                )
            )
    return result


def _snippet(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= 80 else f"{text[:77]}..."
