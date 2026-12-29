"""Who reads each part: the work dir's ``voices.toml``.

Written by hand, by ``draft-voices``, which only ever adds to it, or by
``audition``, which changes the voices a person has just chosen.

One table per voice, each a short recording to imitate and what is said in
it. ``[narrator]`` reads everything nobody else does; the others are named
by a character's id in the cast.
"""

import copy
import hashlib
import shutil
import tomllib
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

import tomlkit
from tomlkit.exceptions import ParseError
from tomlkit.items import Table

from recitation.casting import Reader

VOICES = "voices.toml"
NARRATOR = "narrator"


class VoicesError(ValueError):
    """A ``voices.toml`` that is missing or can't be used."""


@dataclass(frozen=True)
class Voice:
    name: str
    clip: Path
    text: str
    digest: str  # of the recording and its words, so a changed clip is noticed
    speaks: tuple[str, ...] = ()  # languages other than English they are native in


def load_voices(directory: Path) -> dict[str, Voice]:
    path = directory / VOICES
    if not path.exists():
        raise VoicesError(
            f"no {path}: Fish needs a recording of each voice. Run `lecturer draft-voices`, "
            f"or give each a table, starting with [{NARRATOR}], with clip (a WAV file) and "
            "text (what is said in it)"
        )
    try:
        tables = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as error:
        raise VoicesError(f"{path}: {error}") from error
    voices = {}
    for name, table in tables.items():
        if not isinstance(table, dict) or not all(
            isinstance(table.get(key), str) and table[key].strip() for key in ("clip", "text")
        ):
            raise VoicesError(f"{path}: [{name}] needs clip and text")
        clip = (directory / Path(table["clip"]).expanduser()).resolve()
        if not clip.is_file():
            raise VoicesError(f"{path}: [{name}] has no recording at {clip}")
        speaks = table.get("speaks", [])
        if not isinstance(speaks, list) or not all(isinstance(code, str) for code in speaks):
            raise VoicesError(f'{path}: speaks in [{name}] must be a list, like ["fr"]')
        voices[name] = make_voice(name, clip, table["text"], speaks)
    if NARRATOR not in voices:
        raise VoicesError(f"{path}: there is no [{NARRATOR}]")
    return voices


def make_voice(name: str, clip: Path, text: str, speaks: Iterable[str] = ()) -> Voice:
    digest = hashlib.sha256(clip.read_bytes() + text.encode()).hexdigest()
    return Voice(name, clip.resolve(), text.strip(), digest, tuple(speaks))


def cast_already(
    directory: Path, parts: Collection[str] | None = None
) -> tuple[set[str], set[str]]:
    """The parts that have a voice, and the catalogue's readers among them;
    all of the parts, or only those named."""
    tables = {
        name: table
        for name, table in _document(directory).items()
        if parts is None or name in parts
    }
    return set(tables), {str(t["reader"]) for t in tables.values() if "reader" in t}


def add_voices(directory: Path, chosen: Mapping[str, Reader], lines: Mapping[str, int]) -> None:
    """Add newly cast voices, leaving what is there as it is."""
    document = _document(directory)
    if not document:
        for comment in (
            "Who reads each part. [narrator] reads whatever nobody else does.",
            "To recast someone, point clip at another recording and put its words in",
            "text, or delete the table and run draft-voices again.",
            "Clips with a reader number are from LibriTTS-R and MLS (CC BY 4.0), made from",
            "LibriVox recordings: https://www.openslr.org/141/, https://www.openslr.org/94/",
        ):
            document.add(tomlkit.comment(comment))
    for name, reader in chosen.items():
        document[name] = _table(reader, f"voices/{name}.wav", lines.get(name, 0))
    (directory / VOICES).write_text(tomlkit.dumps(document))


def recast(directory: Path, name: str, reader: Reader, clip: Path, lines: int) -> None:
    """Give a part to someone else. The recording it had is left where it is.

    If they were already playing something, that part gets this one's old voice.
    Parts that share this one's recording go on sharing it.
    """
    document = _document(directory)
    before = document[name]["clip"] if name in document else None
    sharing = [o for o, table in document.items() if o != name and table.get("clip") == before]
    for other, table in document.items():
        if other in (name, *sharing):
            continue
        if str(table.get("reader")) == reader.id and name in document:
            document[other] = document[name]
            document[other].pop("chosen", None)
    digest = hashlib.sha256(clip.read_bytes()).hexdigest()[:8]
    kept = directory / "voices" / f"{name}-{reader.id}-{digest}.wav"
    kept.parent.mkdir(exist_ok=True)
    shutil.copyfile(clip, kept)
    document[name] = _table(reader, f"voices/{kept.name}", lines)
    document[name]["chosen"] = True  # by a person, so there is no need to ask again
    for other in sharing:
        document[other] = copy.deepcopy(document[name])
    (directory / VOICES).write_text(tomlkit.dumps(document))


def chosen_by_ear(directory: Path) -> set[str]:
    return {name for name, table in _document(directory).items() if table.get("chosen")}


def current_reader(directory: Path, name: str, known: Mapping[str, Reader]) -> Reader | None:
    """Whoever has the part now, with the recording the book uses, if they are known."""
    table = _document(directory).get(name)
    reader = known.get(str(table.get("reader"))) if table else None
    if table is None or reader is None:
        return None
    clip = (directory / Path(table["clip"]).expanduser()).resolve()
    speaks = tuple(table.get("speaks", reader.speaks))
    return replace(reader, local=str(clip), text=str(table["text"]), speaks=speaks, also=None)


def _table(reader: Reader, clip: str, lines: int) -> Table:
    table = tomlkit.table()
    count = f", {lines} line(s)" if lines else ""
    table.add(tomlkit.comment(f"{reader.accent} {reader.gender}, {reader.pitch} Hz{count}"))
    if reader.heard:
        table.add(tomlkit.comment(reader.heard))
    table["clip"] = clip
    table["text"] = reader.words
    if reader.native:
        table["speaks"] = sorted(reader.native)
    table["reader"] = reader.id
    return table


def _document(directory: Path) -> tomlkit.TOMLDocument:
    path = directory / VOICES
    try:
        document = tomlkit.parse(path.read_text()) if path.exists() else tomlkit.document()
    except ParseError as error:
        raise VoicesError(f"{path}: {error}") from error
    if odd := [name for name, table in document.items() if not isinstance(table, dict)]:
        raise VoicesError(f"{path}: {odd[0]} isn't a voice")
    return document
