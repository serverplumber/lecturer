"""Writes a book's tags and cover into finished audio files."""

import base64
import shutil
from pathlib import Path

from mutagen.flac import Picture
from mutagen.mp4 import MP4, MP4Cover
from mutagen.oggopus import OggOpus

_FRONT_COVER = 3
_M4B_NAMES = {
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
    is_book = path.suffix == ".m4b"
    wanted = _for_m4b(tags, cover) if is_book else _for_opus(tags, cover)
    audio = MP4(path) if is_book else OggOpus(path)
    if {name: list(audio[name]) for name in audio.keys()} == wanted:  # noqa: SIM118
        return False
    partial = path.with_suffix(f"{path.suffix}.part")
    shutil.copyfile(path, partial)
    audio = MP4(partial) if is_book else OggOpus(partial)
    for name in list(audio.keys()):
        del audio[name]
    for name, value in wanted.items():
        audio[name] = value
    audio.save()
    partial.rename(path)
    return True


def _for_m4b(tags: dict[str, str], cover: bytes | None) -> dict[str, list]:
    wanted: dict[str, list] = {_M4B_NAMES[name]: [value] for name, value in tags.items()}
    if cover:
        png = picture_type(cover) == "image/png"
        kind = MP4Cover.FORMAT_PNG if png else MP4Cover.FORMAT_JPEG
        wanted["covr"] = [MP4Cover(cover, kind)]
    return wanted


def _for_opus(tags: dict[str, str], cover: bytes | None) -> dict[str, list]:
    wanted: dict[str, list] = {name: [value] for name, value in tags.items()}
    if cover:
        picture = Picture()
        picture.type, picture.mime, picture.data = _FRONT_COVER, picture_type(cover) or "", cover
        wanted["metadata_block_picture"] = [base64.b64encode(picture.write()).decode()]
    return wanted
