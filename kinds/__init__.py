"""The kinds of text Lecturer can perform."""

from pathlib import Path

from kinds.base import Job, Review, TextType, Variant, billed_variant, variant_named
from kinds.monograph import Monograph

__all__ = [
    "KINDS",
    "Job",
    "Review",
    "TextType",
    "Variant",
    "billed_variant",
    "load_type",
    "variant_named",
]

KINDS: dict[str, TextType] = {kind.name: kind for kind in (Monograph(),)}


def load_type(directory: Path) -> TextType:
    """The kind of text in a work dir. Every one is a monograph so far."""
    return KINDS["monograph"]
