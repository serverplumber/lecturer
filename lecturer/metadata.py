"""``metadata.toml`` and the cover: what a book's audio files say about it.

Both are drafted from the document by ``extract`` and then the user's to
change, so an existing one is never rewritten.
"""

import shutil
import subprocess
import tempfile
import tomllib
from collections.abc import Callable
from datetime import date
from pathlib import Path

import tomlkit

from extraction import Metadata, read_cover, read_metadata
from lecturer.workdir import COVER, METADATA_FILE, WORKING_TEXT, cover_files
from recitation.tags import picture_type

_FIELDS = ("title", "author", "year", "publisher", "comment")
_HEADER = """\
What the published audio files say about this book, and what the narrator says
before it starts. Change anything here and run publish again for the first;
for the second, run recite and then publish. Only the opening is recorded again.
"""
_NOTES = {
    "year": "Often the year the ebook was made rather than the book's own.",
    "comment": "Your own words, such as a prize the book won. Also read aloud in the opening.",
}


class MetadataError(Exception):
    """``metadata.toml``, or the cover, can't be used as it stands."""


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


def draft_cover(directory: Path) -> Path | None:
    """Save the document's own cover, unless there is a cover already."""
    if cover_files(directory):
        return None
    cover = read_cover((directory / WORKING_TEXT).resolve())
    kind = picture_type(cover) if cover else None
    if cover is None or kind is None:
        return None
    path = directory / f"{COVER}{'.png' if kind == 'image/png' else '.jpg'}"
    path.write_bytes(cover)
    return path


def load_cover(directory: Path, log: Callable[[str], None]) -> bytes | None:
    """The picture to publish, if there is one, as a JPEG or PNG.

    Someone who adds a picture beside the document's own cover wants theirs,
    and of two the later.
    """
    covers = cover_files(directory)
    if not covers:
        return None
    chosen = covers[0]
    if len(covers) > 1:
        original = read_cover((directory / WORKING_TEXT).resolve())
        added = [path for path in covers if path.read_bytes() != original]
        chosen = max(added or covers, key=lambda path: path.stat().st_ctime)
        log(f"several covers: using {chosen.name}")
    cover = chosen.read_bytes()
    return cover if picture_type(cover) else _as_jpeg(chosen)


def _as_jpeg(picture: Path) -> bytes:
    """Any other kind of picture, converted, since audio files hold only two."""
    if shutil.which("ffmpeg") is None:
        raise MetadataError(f"{picture} isn't a JPEG or PNG, and converting it needs ffmpeg")
    with tempfile.TemporaryDirectory() as scratch:
        # Pictures from the web are often misnamed, and ffmpeg believes the
        # name; without one it looks at the contents.
        unnamed = Path(shutil.copyfile(picture, Path(scratch) / "picture"))
        command = ["ffmpeg", "-loglevel", "error", "-i", str(unnamed), "-frames:v", "1"]
        command += ["-q:v", "2", "-c:v", "mjpeg", "-f", "image2pipe", "-"]
        done = subprocess.run(command, capture_output=True, check=False)
    if done.returncode or picture_type(done.stdout) is None:
        raise MetadataError(f"{picture} can't be read as a picture")
    return done.stdout
