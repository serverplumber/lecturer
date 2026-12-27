"""Suggests a recorded reader for each character, for a person to overrule.

No model is involved. The cast's own words (sex, age, accent, "deep",
"boyish") are matched against ``readers.json``, a catalogue of volunteers
reading novels aloud: LibriTTS-R, CC BY 4.0, made from LibriVox recordings.
Storytellers suit this better than the people reading out single sentences
in most speech collections, because the model copies the manner along with
the voice. The accents and pitches are measured by software, not heard by
anyone, and the accents are sometimes wrong.

A character who is a native speaker of something else gets a reader recorded
in that language (MLS, CC BY 4.0, also from LibriVox): the model carries the
accent of the clip into English, and says the character's own words properly.
"""

import io
import json
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path

import numpy as np
import soundfile

SOURCE = "LibriTTS-R"
# The user's own, and no part of Lecturer: a list of ``Reader``s.
CATALOGUE = Path.home() / ".local" / "share" / "lecturer" / "readers.json"
_ROWS = "https://datasets-server.huggingface.co/rows"
_DATASET = "parler-tts/libritts_r_filtered"
_MLS = "facebook/multilingual_librispeech"
_MLS_NAMES = {"fr": "french", "es": "spanish", "it": "italian", "de": "german"}
_TRIES = 6
_NEARBY = 40  # clips to look through for another by the same reader
_ENOUGH = (110, 210)  # letters: about 7 to 13 seconds

# What a cast file may say, and the catalogue's word for it. The first one
# mentioned counts: "American, with some sort of English accent" is American.
_ACCENTS = {
    "american": "American", "canadian": "Canadian", "british": "English", "english": "English",
    "london": "English", "cockney": "English", "scottish": "Scottish", "scotch": "Scottish",
    "scots": "Scottish", "irish": "Irish", "welsh": "Welsh", "australian": "Australian",
    "new zealand": "New zealand", "south african": "South african", "indian": "Indian",
    "german": "German", "french": "French", "chinese": "Chinese", "jamaican": "Jamaican",
    "brit": "English", "francophone": "French", "quebecer": "French", "québécois": "French",
    "quebecois": "French", "hispanophone": "Spanish", "greek": "Eastern european",
    "russian": "Eastern european", "polish": "Eastern european",
    "italian": "Italian", "spanish": "Spanish", "dutch": "Dutch", "czech": "Czech",
}  # fmt: skip
_ACCENT = re.compile(rf"\b({'|'.join(_ACCENTS)})\b", re.IGNORECASE)
_NAMED = f"(?:{'|'.join(_ACCENTS)})"
_LANGUAGE = re.compile(
    r"\b(?:good|great|native|fluent|perfect|decent|poor|bad|accented|broken|in|both|speaks?|but)"
    rf"(?: in| both| his| her| their)* {_NAMED}(?:(?:,| and|, and| or) {_NAMED})*\b(?! accent)",
    re.IGNORECASE,
)
_FROM_TONGUE = {
    "de": ("German",), "fr": ("French",), "it": ("Italian",), "es": ("Spanish", "Latin american"),
    "ru": ("Eastern european",), "pl": ("Eastern european",), "zh": ("Chinese",),
    "nl": ("Dutch",), "cs": ("Czech",),
}  # fmt: skip
_FOREIGN = re.compile(r"non-native|\baccent|broken|limited|halting", re.IGNORECASE)
_NATIVE = re.compile(r"(?<!non-)\bnative\b", re.IGNORECASE)
_POOR = re.compile(r"little|halting|broken|limited|some\b", re.IGNORECASE)
_LOW = re.compile(
    r"\b(deep|low|gruff|grave|heavy|weighty|old|older|elderly|aged|stately|rough|middle-aged|"
    r"gr[ae]y-haired|[5-9]\d)\b",
    re.IGNORECASE,
)
_HIGH = re.compile(
    r"\b(young|boy|boyish|girl|child|light|bright|high|shrill|giggles?|lively|eager|teens?|1\d)\b",
    re.IGNORECASE,
)
_CALM = re.compile(
    r"\b(dry|level|flat|quiet|deadpan|laconic|even|bland|curt|terse|slow)\b", re.IGNORECASE
)


class CastingError(RuntimeError):
    """No reader could be found or fetched."""


@dataclass(frozen=True)
class Reader:
    id: str
    gender: str
    accent: str
    pitch: int  # Hz, as they usually read
    life: float  # how much the pitch moves, as a fraction of it
    split: str
    row: int
    clip: str
    seconds: float
    text: str
    tongue: str = "en"  # the language they are reading in
    speaks: tuple[str, ...] = ()  # others they sound native in
    heard: str = ""  # what somebody said on listening to them
    local: str = ""  # the clip, for one of the company: see ``company.py``
    avoid: bool = False  # nobody wants to hear them again

    @property
    def native(self) -> set[str]:
        return {*self.speaks, self.tongue} - {"en"}


@dataclass(frozen=True)
class Part:
    """What the casting goes by: one character, as the cast file describes them."""

    id: str
    gender: str
    description: str  # age and voice
    languages: dict[str, str]


@cache
def readers() -> tuple[Reader, ...]:
    """The catalogue, or nobody: the company alone may be enough."""
    if not CATALOGUE.exists():
        return ()
    return tuple(Reader(**entry) for entry in json.loads(CATALOGUE.read_text()))


def choose(
    parts: Iterable[Part], taken: Collection[str], company: Mapping[str, Reader] | None = None
) -> dict[str, Reader]:
    """A different reader for each part, the first parts getting the best match."""
    parts = list(parts)
    usual = usual_accent(parts)
    used = set(taken)
    chosen: dict[str, Reader] = {}
    for part in parts:
        reader = shortlist(part, used, usual, company or {}, list(chosen.values()))[0]
        chosen[part.id] = reader
        used.add(reader.id)
    return chosen


def usual_accent(parts: Iterable[Part]) -> tuple[str, ...]:
    """The commonest accent the cast mentions, for those it says nothing about."""
    named = [accent for part in parts if (accent := _accent(part))]
    return max(sorted(set(named)), key=named.count) if named else ("American",)


def shortlist(
    part: Part,
    used: Collection[str],
    usual: tuple[str, ...],
    company: Mapping[str, Reader],
    cast: list[Reader],
) -> list[Reader]:
    """Everyone who could play ``part``, the best match first."""
    known = [*company.values(), *(reader for reader in readers() if reader.id not in company)]
    free = [
        reader
        for reader in known
        if reader.id not in used and not reader.avoid and _fits(part, reader)
    ]
    pool = _natives(part, free)
    for accents in (_accent(part) or usual, usual, ("American", "Canadian")):
        pool = pool or _pool(accents, free)
    if not pool:
        missing = "" if CATALOGUE.exists() else f"; there is no catalogue at {CATALOGUE}"
        raise CastingError(f"nobody is left who could play {part.id}{missing}")
    cast = [reader for reader in cast if reader.gender == pool[0].gender][:12]
    return sorted(pool, key=lambda reader: (_misfit(part, reader, pool, cast), reader.id))


def _natives(part: Part, free: list[Reader]) -> list[Reader]:
    """Readers in the first language of someone whose first language isn't English."""
    tongues = [tongue for tongue, manner in part.languages.items() if _NATIVE.search(manner)]
    if "en" in tongues:
        return []
    return [
        reader
        for reader in free
        if reader.tongue in tongues
        or any(
            tongue in reader.speaks and reader.accent in _FROM_TONGUE.get(tongue, ())
            for tongue in tongues
        )
    ]


def _pool(accents: tuple[str, ...], free: list[Reader]) -> list[Reader]:
    return [
        reader
        for reader in free
        if reader.accent in accents and (reader.tongue == "en" or reader.heard)
    ]


def _fits(part: Part, reader: Reader) -> bool:
    gender = part.gender.lower()
    return gender not in ("male", "female") or reader.gender == gender


def _accent(part: Part) -> tuple[str, ...] | None:
    """The accent they speak English with, or ``None`` if the cast doesn't say.

    Someone whose foreign speech the author has translated has no accent in
    English: they are speaking their own language.
    """
    english = part.languages.get("en", "")
    if found := _ACCENT.search(english):
        return (_ACCENTS[found.group().lower()],)
    if _FOREIGN.search(english):
        for tongue, manner in part.languages.items():
            if tongue in _FROM_TONGUE and "native" in manner:
                return _FROM_TONGUE[tongue]
    return None


def heard_accent(words: str) -> str | None:
    """The accent a listener names, as the catalogue calls it.

    "Brit with good French" is about two languages and one accent, so a
    language they are praised for, or are said to be speaking, doesn't count.
    """
    found = _ACCENT.search(_LANGUAGE.sub("", words))
    return _ACCENTS[found.group().lower()] if found else None


def _misfit(part: Part, reader: Reader, pool: list[Reader], cast: list[Reader]) -> float:
    low, high = _LOW.search(part.description), _HIGH.search(part.description)
    height = 0.5 if bool(low) == bool(high) else 0.15 if low else 0.8
    life = 0.6 if _CALM.search(part.description) else 0.9
    peers = [other for other in pool if other.gender == reader.gender]
    misfit = abs(_rank(reader.pitch, [other.pitch for other in peers]) - height)
    misfit += 0.7 * abs(_rank(reader.life, [other.life for other in peers]) - life)
    # Two people in one conversation shouldn't be told apart by accent alone.
    misfit += 0.3 * any(abs(reader.pitch / other.pitch - 1) < 0.03 for other in cast)
    # Someone a person has listened to is worth more than a better match on paper,
    # and so is someone who is at home in the character's other languages.
    others = {tongue for tongue, manner in part.languages.items() if not _POOR.search(manner)}
    return misfit - 0.4 * bool(reader.heard) - 0.5 * len(others & reader.native)


def _rank(value: float, values: list[float]) -> float:
    """Where ``value`` falls among ``values``, from 0 to 1."""
    return sum(other < value for other in values) / max(1, len(values) - 1)


def fetch_clip(reader: Reader, path: Path) -> None:
    """Download one reader's clip, as a WAV, or copy it if they are one of the company."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if reader.local:
        shutil.copyfile(reader.local, path)
        return
    row = _rows(reader, reader.row, 1)[0]["row"]
    if row["id"] != reader.clip:
        raise CastingError(f"the collection has changed: row {reader.row} isn't {reader.clip}")
    samples, rate = soundfile.read(io.BytesIO(_get(row["audio"][0]["src"])), dtype="float32")
    if samples.ndim > 1:
        samples = samples.mean(axis=1)
    peak = float(np.abs(samples).max(initial=0))
    if not peak:
        raise CastingError(f"{reader.clip} is silent")
    soundfile.write(path, samples * (0.7 / peak), rate, subtype="PCM_16")


def another_sample(reader: Reader, heard: Collection[str]) -> Reader | None:
    """The same voice reading something else: a different clip can change a lot."""
    if not reader.split:  # one of the company, whose clip was kept but not where it is from
        found = next((other for other in readers() if other.id == reader.id), None)
        if found is None:
            return None
        reader = replace(
            reader, split=found.split, row=found.row, tongue=found.tongue, clip=found.clip
        )
    for start in (reader.row + 1, max(0, reader.row - _NEARBY)):  # a reader's clips are together
        for entry in _rows(reader, start, _NEARBY):
            row = entry["row"] | {"at": entry["row_idx"]}
            text = " ".join((row.get("text_original") or row["transcript"]).split())
            if (
                str(row["speaker_id"]) == reader.id
                and row["id"] not in heard
                and _ENOUGH[0] <= len(text) <= _ENOUGH[1]
            ):
                return replace(reader, row=row["at"], clip=row["id"], text=text, local="")
    return None


def _rows(reader: Reader, start: int, count: int) -> list[dict]:
    if reader.tongue == "en":
        dataset, config = _DATASET, "clean" if ".clean" in reader.split else "other"
    else:
        dataset, config = _MLS, _MLS_NAMES[reader.tongue]
    query = {
        "dataset": dataset,
        "config": config,
        "split": reader.split,
        "offset": start,
        "length": count,
    }
    return json.loads(_get(f"{_ROWS}?{urllib.parse.urlencode(query)}"))["rows"]


def _get(url: str) -> bytes:
    for attempt in range(_TRIES):
        try:
            with urllib.request.urlopen(url, timeout=60) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code != 429 and error.code < 500:
                raise CastingError(f"couldn't fetch a voice: {error}") from error
            problem = error
        except OSError as error:
            problem = error
        time.sleep(2**attempt)
    raise CastingError(f"couldn't fetch a voice: {problem}")
