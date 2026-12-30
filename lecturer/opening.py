"""The opening credits: the book presented to the listener, before it starts.

Put together from ``metadata.toml`` and the record of which models were used,
never written by a model: whether a book won a prize is not something to have
guessed. Prizes and the like go in the file's ``comment``, by hand.
"""

import re
from collections.abc import Sequence

from extraction import Metadata
from redaction import ScriptSection, Utterance

OPENING = "Opening credits"

# How the voices' engines are named aloud.
_ENGINES = {"kokoro": "Kokoro", "fish": "Fish Audio"}


def opening(
    metadata: Metadata, engine: str, models: Sequence[str] = (), role: str = ""
) -> ScriptSection:
    """What the narrator says first, one passage to a sentence or remark.

    ``models`` are those that worked on the script, and ``role`` what they did
    to it: "assign the cast".
    """
    passages = [_book(metadata), _sentence(metadata.comment), _reading(engine, models, role)]
    return ScriptSection(OPENING, [Utterance(text) for text in passages if text])


def _book(metadata: Metadata) -> str:
    """As much as is known of who wrote the book, and who published it when."""
    if not metadata.title:
        return ""
    by = f", by {metadata.author}" if metadata.author else ""
    published = f" by {metadata.publisher}" if metadata.publisher else ""
    published += f" in {metadata.year}" if metadata.year else ""
    if not published:
        return _sentence(f"This is {metadata.title}{by}")
    return _sentence(f"{metadata.title}{by}{',' if by else ''} was published{published}")


def _reading(engine: str, models: Sequence[str], role: str) -> str:
    # Versions are in the files' tags; read aloud they are only clutter.
    names = list(dict.fromkeys(re.sub(r" [\d.]+$", "", model) for model in models))
    glossed = f"{' and '.join(names)} to {role} and " if names and role else ""
    return f"This is a reading by Lecturer, using {glossed}{_ENGINES[engine]} to recite."


def _sentence(text: str | None) -> str:
    """``text`` with a full stop, unless it already ends in something."""
    text = (text or "").strip()
    return text if not text or re.search(r"[.!?…][\"'”’)]*$", text) else f"{text}."  # noqa: RUF001
