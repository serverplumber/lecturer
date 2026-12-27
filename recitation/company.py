"""The company: readers somebody has listened to, shared by every book.

The catalogue's accents are software's guesses, and the only thing that can
correct them is a person listening. What one book's auditions teach is kept
here, upstream of any book, so that the next one is cast from voices already
known. It is ``company.toml`` and a clip for each reader, in ``company_dir``.
"""

import shutil
from collections.abc import Iterable
from pathlib import Path

import tomlkit
from tomlkit.exceptions import ParseError

from recitation.casting import CastingError, Reader, heard_accent

COMPANY = "company.toml"


def load_company(home: Path) -> dict[str, Reader]:
    readers = {}
    for name, table in _document(home).items():
        try:
            clip = home / table["clip"]
            readers[name] = Reader(
                id=name,
                gender=table["gender"],
                accent=table["accent"],
                pitch=table["pitch"],
                life=table["life"],
                split="",
                row=0,
                clip=name,
                seconds=0,
                text=table["text"],
                tongue=table.get("reads", "en"),
                speaks=tuple(table.get("speaks", [])),
                heard=table.get("heard", ""),
                local=str(clip),
                avoid=bool(table.get("avoid", False)),
            )
        except (KeyError, TypeError) as error:
            raise CastingError(f"{home / COMPANY}: [{name}] is missing {error}") from error
        if not clip.is_file():
            raise CastingError(f"{home / COMPANY}: [{name}] has no recording at {clip}")
    return readers


def engage(
    home: Path,
    reader: Reader,
    clip: Path,
    heard: str,
    speaks: Iterable[str],
    *,
    avoid: bool = False,
) -> None:
    """Add a reader to the company, or replace what was known of them.

    ``heard`` is what the listener said. An accent named in it overrules the
    catalogue's; with nothing said, what was known already is kept.
    """
    document = _document(home)
    home.mkdir(parents=True, exist_ok=True)
    kept = home / "clips" / f"{reader.id}.wav"
    kept.parent.mkdir(exist_ok=True)
    if clip.resolve() != kept.resolve():
        shutil.copyfile(clip, kept)
    table = tomlkit.table()
    table["heard"] = heard or reader.heard
    table["gender"] = reader.gender
    table["accent"] = heard_accent(heard) or reader.accent
    table["speaks"] = sorted(speaks)
    table["pitch"], table["life"] = reader.pitch, reader.life
    if reader.tongue != "en":
        table["reads"] = reader.tongue
    table["clip"] = f"clips/{reader.id}.wav"
    table["text"] = reader.words
    if avoid:
        table["avoid"] = True
    if not document:
        for comment in (
            "Readers somebody has listened to. Every book is cast from here first.",
            "heard: what they sound like, in your words. accent: in English, one of the",
            "catalogue's names. avoid = true: never cast them again.",
            "Readers are LibriVox volunteers, from LibriTTS-R and MLS (CC BY 4.0):",
            "https://www.openslr.org/141/, https://www.openslr.org/94/",
        ):
            document.add(tomlkit.comment(comment))
    document[reader.id] = table
    (home / COMPANY).write_text(tomlkit.dumps(document))


def _document(home: Path) -> tomlkit.TOMLDocument:
    path = home / COMPANY
    try:
        return tomlkit.parse(path.read_text()) if path.exists() else tomlkit.document()
    except ParseError as error:
        raise CastingError(f"{path}: {error}") from error
