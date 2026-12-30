"""What the pipeline asks of a kind of text.

The verbs know the order of the phases and when money may be spent; a kind
knows what its texts contain and how they are performed. Everything one kind
does differently from another belongs behind ``TextType``, so that adding a
kind never means adding a branch to the verbs. Kinds never import each other.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from extraction import Extraction
from redaction import Estimate, Provider, Script
from redaction.usage import UsageRecord


class KindError(ValueError):
    """Something was asked of a kind of text that it doesn't do."""


@dataclass(frozen=True)
class Variant:
    """One script a kind can write, into ``redactions/<name>/``.

    A ``billed`` variant is only ever built when asked for by name, behind
    the estimate and confirmation; the others are free to build on demand.
    """

    name: str
    billed: bool = False


@dataclass(frozen=True)
class Reading:
    """One way of reciting a script, into ``audio/<name>/``.

    Usually a variant read as it stands. Two readings may share a variant,
    and differ in who speaks. ``suffix`` follows the book's title on the
    ``.m4b``, to tell a listener which reading it is. ``model_role`` is what a
    model did for a billed variant, as the opening credits put it: "using Claude
    Opus to assign the cast".
    """

    name: str
    variant: Variant
    suffix: str = ""
    model_role: str = ""


@dataclass(frozen=True)
class Review:
    """The contents of ``review.md``.

    ``findings`` are the counts reported in the terminal, one phrase each;
    empty means there is nothing for a human to look at.
    """

    text: str
    findings: list[str] = field(default_factory=list)


class Job(Protocol):
    """One variant of one book, set up but not yet run.

    Building a job spends nothing. ``stale``, ``pending`` and ``estimate``
    say what running it would cost, so the caller can ask first; ``prepare``
    and ``redact`` are the steps that may bill. ``usage`` stays readable after
    ``redact`` has raised ``ProviderError``, so that work already paid for is
    still recorded; ``review`` describes a finished script.
    """

    variant: Variant
    tagger: Provider | None

    def stale(self) -> str | None:
        """A warning about cached work this run can't reuse, if there is any."""
        ...

    def pending(self) -> list[str]:
        """The billed steps still to run, in words; empty when there are none."""
        ...

    def estimate(self) -> Estimate:
        """The same steps, priced. Needs a provider with free token counting."""
        ...

    def prepare(self) -> None:
        """Whatever has to be drafted before ``redact`` can start."""
        ...

    def redact(self) -> Script: ...

    def review(self) -> Review: ...

    def summary(self, script: Script) -> str:
        """What was done to the text, for the terminal."""
        ...

    def usage(self) -> UsageRecord | None:
        """The billed work so far, or ``None`` if there was none."""
        ...


class TextType(Protocol):
    """A kind of text: which scripts it can write, and how."""

    name: str
    variants: tuple[Variant, ...]
    readings: tuple[Reading, ...]
    default: Variant  # what a bare ``redact`` writes; always free
    comment: str  # the comment tag on every published file

    def job(
        self,
        extraction: Extraction,
        directory: Path,
        variant: Variant,
        *,
        llm: Provider | None = None,
        tagger: Provider | None = None,
        elocution_dir: Path | None = None,
        skip: Callable[[str], bool] | None = None,
        log: Callable[[str], None] = lambda message: None,
    ) -> Job:
        """Set up ``variant``. A billed one needs ``llm``; ``tagger`` is the
        cheap model that marks language switches, if that was asked for.
        ``skip`` names the sections a billed variant is not to spend on, when
        only some were asked for; the script still covers the whole book.
        Raises ``KindError`` for an option this kind has no use for.
        """
        ...

    def perform(self, script: Script, reading: Reading, directory: Path) -> Script:
        """The script as ``reading`` speaks it, with ``speaker`` left only on
        lines that somebody other than the narrator's voice reads."""
        ...

    def skip(self, title: str) -> bool:
        """Whether a section is left unspoken unless asked for."""
        ...


def billed_variant(kind: TextType) -> Variant:
    """The variant ``--llm`` means."""
    for variant in kind.variants:
        if variant.billed:
            return variant
    raise KindError(f"no variant of {kind.name} uses a model yet")


def reading_named(kind: TextType, name: str) -> Reading:
    """The reading called ``name``."""
    for reading in kind.readings:
        if reading.name == name:
            return reading
    names = ", ".join(reading.name for reading in kind.readings)
    raise KindError(f"{kind.name} has no {name} reading (it has: {names})")


def variant_named(kind: TextType, name: str) -> Variant:
    """The variant called ``name``."""
    for variant in kind.variants:
        if variant.name == name:
            return variant
    names = ", ".join(variant.name for variant in kind.variants)
    raise KindError(f"{kind.name} has no {name} variant (it has: {names})")
