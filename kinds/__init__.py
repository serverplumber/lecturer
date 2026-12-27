"""The kinds of text Lecturer can perform."""

import tomllib
from pathlib import Path

from kinds.base import (
    Job,
    KindError,
    Reading,
    Review,
    TextType,
    Variant,
    billed_variant,
    reading_named,
    variant_named,
)
from kinds.fiction import Fiction
from kinds.monograph import Monograph

__all__ = [
    "KINDS",
    "TYPE_FILE",
    "Job",
    "KindError",
    "Reading",
    "Review",
    "TextType",
    "Variant",
    "billed_variant",
    "load_type",
    "reading_named",
    "record_type",
    "variant_named",
]

KINDS: dict[str, TextType] = {kind.name: kind for kind in (Monograph(), Fiction())}

TYPE_FILE = "type.toml"


def load_type(directory: Path) -> TextType:
    """The kind of text in a work dir: what its ``type.toml`` says, or a monograph."""
    path = directory / TYPE_FILE
    if not path.exists():
        return KINDS["monograph"]
    try:
        name = tomllib.loads(path.read_text()).get("type")
    except tomllib.TOMLDecodeError as error:
        raise KindError(f"{path}: {error}") from error
    if not isinstance(name, str) or name not in KINDS:
        raise KindError(f"{path}: type is {name!r}, not one of {', '.join(sorted(KINDS))}")
    return KINDS[name]


def record_type(directory: Path, name: str) -> None:
    """Record what kind of text a work dir holds."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / TYPE_FILE).write_text(
        f"# What kind of text this is: {', '.join(sorted(KINDS))}.\n"
        "# After changing it, run extract and redact again.\n"
        f'type = "{name}"\n'
    )
