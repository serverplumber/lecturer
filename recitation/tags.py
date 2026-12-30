"""Writes a book's tags and cover into finished audio files."""

import shutil
from pathlib import Path

from mutagen.mp4 import MP4, MP4Cover

_NAMES = {
    "title": "\xa9nam",
    "artist": "\xa9ART",
    "album": "\xa9alb",
    "albumartist": "aART",
    "genre": "\xa9gen",
    "date": "\xa9day",
    "comment": "\xa9cmt",
    "copyright": "cprt",
    "encoder": "\xa9too",
}


def picture_type(picture: bytes) -> str | None:
    """The MIME type of a JPEG or PNG, the two that audio files can hold."""
    if picture.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if picture.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return None


def retag(path: Path, tags: dict[str, str], cover: bytes | None) -> bool:
    """Give a file exactly these tags and this cover, its sound untouched.

    ``False``, with nothing written, if it had them already. The change is
    made to a copy that then takes the file's place, since an interruption
    would otherwise leave a broken file that looks finished.
    """
    wanted = _entries(tags, cover)
    audio = MP4(path)
    if {name: list(audio[name]) for name in audio.keys()} == wanted:  # noqa: SIM118
        return False
    partial = path.with_suffix(f"{path.suffix}.part")
    shutil.copyfile(path, partial)
    audio = MP4(partial)
    for name in list(audio.keys()):
        del audio[name]
    for name, value in wanted.items():
        audio[name] = value
    audio.save()
    partial.rename(path)
    return True


def chapter_titles(path: Path) -> list[str]:
    """The chapters marked inside an ``.m4b``."""
    return [chapter.title for chapter in MP4(path).chapters or []]


def _entries(tags: dict[str, str], cover: bytes | None) -> dict[str, list]:
    wanted: dict[str, list] = {
        _NAMES[name]: [value] for name, value in tags.items() if name != "tracknumber"
    }
    if track := tags.get("tracknumber"):
        wanted["trkn"] = [(int(track), 0)]
    if cover:
        png = picture_type(cover) == "image/png"
        kind = MP4Cover.FORMAT_PNG if png else MP4Cover.FORMAT_JPEG
        wanted["covr"] = [MP4Cover(cover, kind)]
    return wanted
