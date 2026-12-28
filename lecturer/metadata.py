"""``metadata.toml``: what a book's audio files say about it.

Drafted from the document by ``extract`` and then the user's to edit, so an
existing file is never rewritten.
"""

import tomllib
from datetime import date
from pathlib import Path

import tomlkit

from extraction import Metadata, read_metadata
from lecturer.workdir import METADATA_FILE, WORKING_TEXT

_FIELDS = ("title", "author", "year", "publisher", "comment")
_HEADER = """\
What the published audio files say about this book. Change anything here and
run publish again; the audio itself is not redone.
"""
_NOTES = {
    "year": "Often the year the ebook was made rather than the book's own.",
    "comment": "Your own words, added after the line saying the file was made with Lecturer.",
}


class MetadataError(Exception):
    """``metadata.toml`` can't be used as it stands."""


def draft_metadata(directory: Path) -> bool:
    """Write ``metadata.toml`` from the document, unless there is one already."""
    path = directory / METADATA_FILE
    if path.exists():
        return False
    found = read_metadata((directory / WORKING_TEXT).resolve())
    document = tomlkit.document()
    for line in _HEADER.splitlines():
        document.add(tomlkit.comment(line))
    for name in _FIELDS:
        document.add(tomlkit.nl())
        if note := _NOTES.get(name):
            document.add(tomlkit.comment(note))
        document.add(name, tomlkit.item(getattr(found, name) or ""))
    path.write_text(tomlkit.dumps(document))
    return True


def load_metadata(directory: Path) -> Metadata:
    """What ``metadata.toml`` says. An empty entry counts as not known."""
    path = directory / METADATA_FILE
    try:
        entries = tomllib.loads(path.read_text())
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise MetadataError(f"{path}: {error}") from error
    if unknown := entries.keys() - set(_FIELDS):
        raise MetadataError(
            f"{path}: no such entry: {', '.join(sorted(unknown))} (there are: {', '.join(_FIELDS)})"
        )
    for name, value in entries.items():
        # A year is as natural without its quotes as with them.
        if isinstance(value, bool) or not isinstance(value, str | int | date):
            raise MetadataError(f"{path}: {name} should be text in quotes")
    return Metadata(**{name: str(value).strip() or None for name, value in entries.items()})
