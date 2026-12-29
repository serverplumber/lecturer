"""Ask a model what a listener should hear in place of a picture.

What comes back is a draft for ``figures.toml``, where a person can correct
it. A listener who can't see has no way to check it, and a wrong description
sounds as sure as a right one, so the model is asked to say when it is unsure
and its doubt is kept beside the words.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import pymupdf
from pydantic import BaseModel

from redaction.providers import MediaType, Picture

# Few enough that each gets looked at; enough that the notes aren't resent for each.
BATCH = 8

_SMALL, _LARGE = 200, 1500  # pixels
_HEAVY = 3_000_000  # bytes
_SENDABLE: dict[str, MediaType] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}

PICTURES_SYSTEM = """\
You are preparing an audiobook for a listener who cannot see. Some of the book is \
printed as pictures. For each picture you are given its name, the picture, and the \
passages where it stands, marked [figure ...]. Write what the listener should hear at \
that point. Answer once for each picture, with:

- ref: the picture's name, exactly as given.
- kind: "words" if it is mainly lettering that belongs to the text; "description" if it \
is a drawing, photograph, map or diagram; "ornament" if it only divides or decorates; \
"nothing" if the listener misses nothing, as with a publisher's logo.
- script: what is to be said. Empty for "ornament" and "nothing".
- doubt: empty if you are sure. Otherwise, in one sentence, what you could not read or \
make out, or which of two readings you chose. The listener cannot check you, so say so \
whenever you are guessing.

For "words", copy the letters exactly as printed and add nothing, not even for made-up \
words. Keep separate lines on separate lines, without dashes or rules between them. The \
script is spoken in the middle of the author's sentence.

For "description", write plain spoken prose, in the book's own language. Say what the \
picture shows and what it adds; do not repeat what the passage already says, interpret \
beyond what is there, or begin with "This image". Start so that it is plain a picture is \
being described: "In the drawing," or "The diagram shows". A drawing needs one to three \
sentences. A diagram that an argument rests on needs as many as it takes to follow the \
argument: go through it in a sensible order, name the points and lines by their letters, \
and say how they lie to one another. If a caption or label is printed, include it. Do \
not give away what the passage has not told yet.\
"""


class Answer(BaseModel):
    ref: str
    kind: Literal["words", "description", "ornament", "nothing"]
    script: str
    doubt: str


class PictureScripts(BaseModel):
    pictures: list[Answer]


@dataclass(frozen=True)
class Question:
    """One picture as the model is shown it."""

    picture: Picture
    alt: str
    passages: Sequence[str]

    def text(self) -> str:
        lines = [f"Picture {self.picture.name}"]
        if self.alt:
            lines.append(f"The ebook's own label: {self.alt}")
        return "\n\n".join([*lines, "Where it stands:", *self.passages])


def ask_for(questions: Sequence[Question]) -> str:
    """The request to go with the questions' pictures."""
    return "\n\n---\n\n".join(question.text() for question in questions)


def as_shown(name: str, image: bytes, suffix: str) -> Picture | None:
    """A picture in a form and size the model can read, or ``None`` if it can't be opened."""
    try:
        opened = pymupdf.Pixmap(image)
    except (pymupdf.mupdf.FzErrorBase, ValueError):
        return None
    if not opened.width or not opened.height:
        return None
    short, long = sorted((opened.width, opened.height))
    scale = min(max(1.0, _SMALL / short), _LARGE / long)
    media = _SENDABLE.get(suffix.lower())
    if scale == 1 and media and len(image) <= _HEAVY:
        return Picture(name, media, image)
    if opened.colorspace is None or opened.colorspace.n > 3:
        opened = pymupdf.Pixmap(pymupdf.csRGB, opened)
    if scale != 1:
        width, height = (max(1, round(side * scale)) for side in (opened.width, opened.height))
        opened = pymupdf.Pixmap(opened, width, height, None)
    return Picture(name, "image/png", opened.tobytes("png"))
