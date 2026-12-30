"""The scholarly monograph: the author lecturing from their own book.

The apparatus is what sets it apart. Footnotes are dropped, respoken as
asides or read verbatim, which is what the three variants are; citations are
dictated rather than read as written; and sections that are all apparatus are
left unspoken.
"""

import re
from collections.abc import Callable
from pathlib import Path

from extraction import Extraction, Figure, SceneBreak
from kinds.base import KindError, Reading, Review, Variant
from redaction import (
    BARE_AUTHORS,
    Cantillator,
    Elocutor,
    Estimate,
    FootnoteWeaver,
    Glossator,
    LanguageTagger,
    NearMiss,
    NoteDropper,
    Provider,
    Redactor,
    RevertedParagraph,
    Script,
    SeamMender,
    System,
    TongueInterpreter,
    bare_author_system,
    default_systems,
    ensure_synopsis,
    estimate_gloss_cost,
)
from redaction.elocution.bibliography import parse_bibliography, sniff_style
from redaction.elocution.citation_pairing import pair_sigla
from redaction.providers import AnthropicProvider
from redaction.usage import UsageRecord, new_record

BOOK = Variant("book")
GLOSSED = Variant("glossed", billed=True)
VERBATIM = Variant("verbatim")

# Sections that are scholarly apparatus, not lecture: nobody wants ninety
# minutes of impeccably pronounced bibliography. The CLI skips titles
# matching this by default; --sections overrides.
_APPARATUS = re.compile(
    r"front matter|bibliograph|index|contents|acknowledg|abbreviation|"
    r"list of (figures|tables|illustrations|maps)|copyright|^notes?$",
    re.IGNORECASE,
)


class Monograph:
    name = "monograph"
    variants: tuple[Variant, ...] = (BOOK, GLOSSED, VERBATIM)
    readings: tuple[Reading, ...] = tuple(
        Reading(
            variant.name,
            variant,
            "" if variant == BOOK else f" ({variant.name})",
            "retell the footnotes" if variant.billed else "",
        )
        for variant in (BOOK, GLOSSED, VERBATIM)
    )
    default = BOOK
    # Metadata is otherwise a dry list of facts about someone else's book, so
    # this is the one field that's fair to spend on the software that made
    # the file, not the book.
    comment = (
        "Made with Lecturer (https://github.com/serverplumber/lecturer), an open-source "
        "pipeline that turns monographs into audiobooks read in the author's own voice."
    )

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
    ) -> "MonographJob":
        if skip is not None:
            raise KindError("a monograph can't be glossed in part yet; leave out --sections")
        return MonographJob(extraction, directory, variant, llm, tagger, elocution_dir, log)

    def perform(self, script: Script, reading: Reading, directory: Path) -> Script:
        return script

    def skip(self, title: str) -> bool:
        return bool(_APPARATUS.search(title))


class MonographJob:
    def __init__(
        self,
        extraction: Extraction,
        directory: Path,
        variant: Variant,
        llm: Provider | None,
        tagger: Provider | None,
        elocution_dir: Path | None,
        log: Callable[[str], None],
    ) -> None:
        self.variant = variant
        self.tagger = tagger
        # An ornament in a monograph is only an ornament, and nothing speaks
        # a picture yet.
        self._extraction = extraction.putting_back(SceneBreak, Figure)
        self._directory = directory
        self._elocution_dir = elocution_dir
        self._log = log
        self._near_misses: list[NearMiss] = []
        self._synopsis_path = directory / "synopsis.txt"
        self._synopsis = (
            self._synopsis_path.read_text().strip() if self._synopsis_path.exists() else None
        )
        self._interpreter = (
            TongueInterpreter(provider=tagger, cache_path=directory / "tongue_cache.json", log=log)
            if tagger is not None
            else None
        )
        self._glossator: Glossator | None = None
        self._weaver: Redactor = FootnoteWeaver() if variant == VERBATIM else NoteDropper()
        if variant.billed:
            if llm is None:
                raise ValueError(f"the {variant.name} variant needs a model")
            self._weaver = self._glossator = Glossator(
                provider=llm,
                cache_path=directory / "gloss_cache.json",
                synopsis=self._synopsis,
                log=log,
                rejects_path=directory / "gloss_rejects.json",
            )

    def stale(self) -> str | None:
        if self._glossator is None:
            return None
        stale = self._glossator.stale_cache_entries(self._mended())
        if not stale:
            return None
        return (
            f"{stale} of {self._glossator.cache_size} cached gloss(es) in "
            f"gloss_cache.json don't match any paragraph under {self._glossator.provider.label} "
            "— most likely glossed under a different model family or prompt; those "
            "paragraphs will be re-sent and re-billed this run"
        )

    def pending(self) -> list[str]:
        if self._glossator is None:
            return []
        steps = []
        if self._synopsis is None:
            steps.append("draft this book's synopsis.txt with one real billed call")
        if remaining := len(self._glossator.pending_paragraphs(self._mended())):
            word = "paragraph" if remaining == 1 else "paragraphs"
            steps.append(f"gloss {remaining} remaining {word}")
        return steps

    def estimate(self) -> Estimate:
        if self._glossator is None:
            raise ValueError(f"the {self.variant.name} variant costs nothing to estimate")
        provider = self._glossator.provider
        if not isinstance(provider, AnthropicProvider):
            raise ValueError(f"{provider.label} has no free token count to estimate from")
        return estimate_gloss_cost(self._extraction, provider, self._directory, self._synopsis)

    def prepare(self) -> None:
        """Draft the synopsis, the one billed call that comes before the glossing."""
        if self._glossator is None or self._synopsis is not None:
            return
        self._synopsis = ensure_synopsis(
            self._extraction, self._glossator.provider, self._synopsis_path, log=self._log
        )
        self._glossator.use_synopsis(self._synopsis)

    def redact(self) -> Script:
        """Apply every redactional layer, in order, to the extracted text.

        Citations are dictated right after the weaving, so that a woven-in
        note's own citations get spoken too, and the interpreter runs once
        the deterministic tagger has handled the writing systems.
        """
        elocutor = Elocutor(
            (
                *default_systems(elocution_dir=self._elocution_dir, directory=self._directory),
                *_bare_author_systems(self._extraction),
            )
        )
        layers: list[Redactor] = [
            SeamMender(),
            self._weaver,
            elocutor,
            LanguageTagger(),
            *([self._interpreter] if self._interpreter is not None else []),
            Cantillator(),
        ]
        script = Script.from_extraction(self._extraction)
        for layer in layers:
            script = layer.redact(script)
        self._near_misses = elocutor.near_misses
        return script

    def review(self) -> Review:
        reverted = self._glossator.reverted if self._glossator is not None else []
        return _review(self._near_misses, reverted, self.variant)

    def summary(self, script: Script) -> str:
        notes = sum(len(section.footnotes) for section in self._extraction.sections)
        if self.variant == BOOK:
            return f"all {notes} notes dropped"
        unwoven = sum(len(section.footnotes) for section in script.sections)
        return f"{notes - unwoven} digressions woven, {unwoven} notes left unwoven"

    def usage(self) -> UsageRecord | None:
        glossator = self._glossator
        if glossator is None or not glossator.calls:
            return None
        return new_record(
            provider_label=glossator.provider.label,
            input_tokens=glossator.gloss_input_tokens,
            output_tokens=glossator.gloss_output_tokens,
            cache_creation_input_tokens=glossator.gloss_cache_creation_tokens,
            cache_read_input_tokens=glossator.gloss_cache_read_tokens,
            calls=glossator.calls,
            truncated=glossator.gloss_truncated,
        )

    def _mended(self) -> Script:
        """The script as the glossator receives it, which its cache is keyed on."""
        return SeamMender().redact(Script.from_extraction(self._extraction))


def _review(
    near_misses: list[NearMiss], reverted: list[RevertedParagraph], variant: Variant
) -> Review:
    """Two independent "look here" lists, neither of them a diagnosis.

    A near-miss is a known siglum sitting next to something locator-shaped
    that the grammar didn't accept. A reverted paragraph is one whose model
    response either wasn't usable or didn't reproduce the source verbatim, so
    it fell back to the deterministic weave; it isn't cached, so a later
    ``redact --llm`` run will bill it again. Either way, enough context is
    given for a human to act by hand, not a guess at the underlying cause.
    """
    if not near_misses and not reverted:
        return Review(
            f"# Review — {variant.name}\n\n"
            "Nothing to review — every citation-shaped span converted, and every "
            "paragraph sent to the model was glossed successfully.\n"
        )
    findings = []
    lines = [f"# Review — {variant.name}\n"]
    if near_misses:
        findings.append(f"{len(near_misses)} unconverted citation(s)")
        lines.append(f"## {len(near_misses)} citation-shaped span(s) Elocutor didn't convert\n")
        lines.append(
            "Not a diagnosis: a known siglum sits next to something locator-ish (a "
            "missing space, OCR noise, a shape the system doesn't cover...) that the "
            "grammar didn't accept. Check the context below and fix by hand if it's "
            "worth it.\n"
        )
        for miss in near_misses:
            lines.append(
                f'- **{miss.section}**, {miss.location} — `[{miss.system}]` "{miss.siglum}"'
            )
            lines.append(f"  > {miss.context}")
        lines.append("")
    if reverted:
        findings.append(f"{len(reverted)} paragraph(s) reverted to verbatim weaving")
        lines.append(f"## {len(reverted)} paragraph(s) reverted to verbatim weaving\n")
        lines.append(
            "Not cached, so a later `redact --llm` run retries (and re-bills) each of "
            "these — worth glossing by hand instead if one keeps failing. Not a "
            "diagnosis: the reason names what went wrong mechanically, not why. A "
            "response the faithfulness guard rejected is kept, every attempt, in the "
            "work dir's `gloss_rejects.json`, next to the paragraph it was checked "
            "against.\n"
        )
        for paragraph in reverted:
            refs = ", ".join(f"[^{ref}]" for ref in paragraph.refs)
            lines.append(f"- **{paragraph.section_title}**, {refs} — {paragraph.reason}")
            lines.append(f"  > {paragraph.context}")
        lines.append("")
    return Review("\n".join(lines) + "\n", findings)


def _bare_author_systems(extraction: Extraction) -> tuple[System, ...]:
    """Bare-cited authors beyond ``bare_authors.py``'s own closed list.

    Which classical authors are conventionally cited bare (one well-known
    work, no siglum needed — "Cassius Dio, 57.25.8") turned out to be a
    fact about the *author*, not about any one book's own bibliography:
    Livy is cited exactly that way in ``temple_gates`` too, but has no
    separate bibliography entry there at all, so a purely document-derived
    check can't confirm him — that's why the well-evidenced cases live in
    ``bare_authors.py``'s closed ``BARE_AUTHORS`` instead, applied
    universally via ``default_systems()``. This function is the
    supplementary layer for whatever a *specific* document's own
    bibliography independently confirms beyond that closed list — reads
    ``sniff_style`` → ``parse_bibliography`` → ``pair_sigla`` off the
    extraction's own bibliography and footnotes; every step already
    abstains rather than guesses when its own evidence is thin (an
    unrecognised bibliography style, or no bibliography section at all),
    so a document with nothing new to confirm just contributes no extra
    system, silently, rather than needing its own opt-out.
    """
    raw_entries = [entry for section in extraction.sections for entry in section.bibliography]
    if not raw_entries:
        return ()
    style = sniff_style(raw_entries)
    entries = parse_bibliography(raw_entries, style)
    pairings = pair_sigla(entries, extraction.footnotes)
    bare_authors = [
        pairing.author
        for pairing in pairings
        if pairing.siglum is None and pairing.author not in BARE_AUTHORS
    ]
    return (bare_author_system(bare_authors),) if bare_authors else ()
