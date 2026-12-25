"""The pipeline phases, shared by more than one verb.

Each ``_*_phase`` function runs one stage of extract -> redact -> recite ->
publish and logs its own summary; verbs in ``lecturer.controllers`` call
these rather than reimplementing the phase logic per command.
"""

import re
from collections import Counter
from pathlib import Path

from extraction import Extraction, UnsupportedFormatError, extract, read_metadata
from kinds import Job, KindError, TextType, load_type, variant_named
from lecturer.figures import FIGURES, FiguresError, settle_figures
from lecturer.io import (
    ScriptError,
    read_redactions,
    write_redactions,
    write_review,
    write_sections,
)
from lecturer.workdir import WORKING_TEXT, prepare_workdir, section_stem
from redaction import PROVIDERS, ProviderError, Script, find_notation, price_tokens
from redaction.ledger import Ledger
from redaction.providers import AnthropicProvider
from redaction.usage import append_usage

_DEFAULT_ELOCUTION_DIR = Path.home() / ".config" / "lecturer" / "elocution"


def _provider(app, defaults):
    provider = PROVIDERS[app.pargs.provider](
        model=app.pargs.model or defaults[app.pargs.provider],
        base_url=app.pargs.base_url,
        effort=app.pargs.effort,
    )
    if isinstance(provider, AnthropicProvider):
        Ledger().watch(provider, Path(app.pargs.output or ".").resolve().name)
    return provider


def _elocution_dir(app) -> Path:
    """Where the shared sigla canon (``redaction.elocution.canon``'s tier 1) lives.

    Ordinary Cement config precedence: the ``[lecturer] elocution_dir``
    setting in ``lecturer.conf`` (any of Cement's usual locations), or a
    ``LECTURER_ELOCUTION_DIR`` environment variable, with a plain XDG-style
    default so a real install needs no setup at all. ``main()`` layers a
    repo-local, gitignored ``lecturer.conf`` on top of all of that when one
    exists — see there for why: it lets a dev checkout and an installed copy
    on the same machine each keep their own canon rather than silently
    sharing one through ``~/.config/lecturer/lecturer.conf``.
    """
    value = app.config.get("lecturer", "elocution_dir", fallback=None)
    return Path(value).expanduser() if value else _DEFAULT_ELOCUTION_DIR


def _section_skip(kind: TextType, sections: str | None):
    if sections:
        wanted = re.compile(sections, re.IGNORECASE)
        return lambda title: not wanted.search(title)
    return kind.skip


def _extract_phase(app, directory: Path, document: Path | None) -> Extraction | None:
    document = document or (directory / WORKING_TEXT).resolve()
    copy = prepare_workdir(document, directory)
    app.log.info(f"working directory ready: {directory}/{WORKING_TEXT}")
    try:
        extraction = extract(copy)
    except UnsupportedFormatError as error:
        app.log.error(f"{error}; nothing extracted")
        app.exit_code = 1
        return None
    try:
        extraction, figures = settle_figures(extraction, directory, load_type(directory).skip)
    except (FiguresError, KindError) as error:
        app.log.error(str(error))
        app.exit_code = 1
        return None
    sections_dir = write_sections(extraction, directory)
    notes = sum(len(section.footnotes) for section in extraction.sections)
    breaks = sum(s.text.count(entry.marker) for s in extraction.sections for entry in s.breaks)
    marks = f", {breaks} scene breaks" if breaks else ""
    app.log.info(
        f"extracted {len(extraction.sections)} sections ({notes} footnotes{marks}) "
        f"into {sections_dir}"
    )
    if figures.total:
        app.log.info(
            f"{figures.total} picture(s) in {directory / FIGURES}: {figures.breaks} taken as "
            f"scene breaks, {figures.waiting} still without a script or recording"
        )
    return extraction


def _persist_usage(app, directory: Path, job: Job) -> None:
    """Persist a job's real usage — called on success *and* on a crash.

    A ``ProviderError`` mid-run doesn't unwind the job's own counters;
    whatever it billed before the failure (real money, real cache entries
    already written) must not vanish from ``gloss_usage.jsonl`` just because
    the redaction didn't finish — a later ``estimate-gloss`` would otherwise
    never see it. No-op for a job that never reached a billed call.
    """
    record = job.usage()
    if record is None:
        return
    append_usage(directory / "gloss_usage.jsonl", record)
    dollars = price_tokens(
        record.provider_label.partition("/")[2],
        input_tokens=record.input_tokens,
        cache_creation_tokens=record.cache_creation_input_tokens,
        cache_read_tokens=record.cache_read_input_tokens,
        output_tokens=record.output_tokens,
    )
    cost = f"${dollars:.2f}" if dollars is not None else "no pricing on file"
    app.log.info(
        f"glossator billed {record.calls} call(s) this run: {record.input_tokens} input + "
        f"{record.cache_creation_input_tokens} cache-write + {record.cache_read_input_tokens} "
        f"cache-read + {record.output_tokens} output tokens on {record.provider_label} "
        f"— real cost: {cost}"
    )


def _redact_phase(app, directory: Path, job: Job) -> Script:
    variant = job.variant.name
    try:
        script = job.redact()
    except ProviderError as error:
        _persist_usage(app, directory, job)
        app.log.error(f"redaction failed: {error} (finished paragraphs are cached)")
        app.exit_code = 1
        raise SystemExit(app.exit_code) from error
    redactions_dir = write_redactions(script, directory, variant)
    review = job.review()
    review_path = write_review(review, directory, variant)
    if review.findings:
        app.log.warning(f"{' and '.join(review.findings)} — see {review_path}")
    tongues = Counter(
        utterance.lang
        for section in script.sections
        for utterance in section.utterances
        if utterance.lang != "en"
    )
    spoken = ", ".join(f"{lang} ({count})" for lang, count in tongues.most_common())
    app.log.info(
        f"redacted into {redactions_dir}: {job.summary(script)}"
        + (f", other tongues: {spoken}" if tongues else "")
    )
    _enter_notation(app, directory, script)
    tagger = job.tagger
    if tagger is not None and (tagger.input_tokens or tagger.output_tokens):
        app.log.info(
            f"interpreter used {tagger.input_tokens} input + "
            f"{tagger.output_tokens} output tokens on {tagger.label}"
        )
    _persist_usage(app, directory, job)
    return script


def _enter_notation(app, directory: Path, script: Script) -> None:
    """Enter the script's exponents, primes and the like in ``lexicon.json``."""
    skip = load_type(directory).skip
    spoken = Script([section for section in script.sections if not skip(section.title)])
    notation = find_notation(spoken)
    if not notation:
        return
    # Imported here because the package brings the speech engine with it.
    from recitation.lexicon import merge

    path = directory / "lexicon.json"
    added, unread = merge(path, notation)
    if added:
        app.log.info(f"{added} written form(s) such as 3² given entries in {path}")
    if unread:
        app.log.warning(f"{unread} written form(s) have no reading yet — see the notes in {path}")


def _recite_phase(
    app,
    directory: Path,
    script: Script,
    variant: str,
    *,
    skip,
    voice: str = "af_kore+af_aoede",
    speed: float = 1.0,
):
    # Imported here so runs that stop at text never load onnxruntime.
    from recitation import KokoroReciter, Lexicon, recite

    lexicon = Lexicon.load(directory / "lexicon.json")
    if lexicon is not None:
        app.log.info(f"lexicon: {len(lexicon.entries)} pronunciation entries")
    reciter = KokoroReciter(voice=voice, speed=speed, lexicon=lexicon, log=app.log.info)
    audio_dir = recite(
        script, directory, reciter, stem=section_stem, log=app.log.info, skip=skip, variant=variant
    )
    silenced = ", ".join(f"{lang} ({count})" for lang, count in reciter.skipped.most_common())
    app.log.info(f"audio in {audio_dir}" + (f"; left unspoken: {silenced}" if silenced else ""))


def _publish_phase(app, directory: Path, script: Script, variant: str, *, skip):
    from recitation import publish

    metadata = read_metadata((directory / WORKING_TEXT).resolve())
    playlist = publish(
        script,
        directory,
        stem=section_stem,
        log=app.log.info,
        skip=skip,
        variant=variant,
        metadata=metadata,
        comment=load_type(directory).comment,
    )
    if playlist is None:
        app.log.warning("nothing to publish: no recited sections found")
    else:
        app.log.info(f"playlist ready: {playlist}")


def _ensure_redactions(app, directory: Path) -> Script | None:
    """The variant's script, redacting first when it doesn't exist yet.

    Free deterministic variants are built on demand — the deps do their
    magic. A billed one costs tokens and judgement, so it is never built
    implicitly: run ``redact --llm`` yourself.
    """
    kind = load_type(directory)
    variant = getattr(app.pargs, "variant", kind.default.name)
    try:
        script = read_redactions(directory, variant)
    except ScriptError as error:
        app.log.error(str(error))
        app.exit_code = 1
        return None
    if script is not None:
        return script
    try:
        wanted = variant_named(kind, variant)
    except KindError as error:
        app.log.error(str(error))
        app.exit_code = 1
        return None
    if wanted.billed:
        app.log.error(
            f"no {variant} redactions in {directory}, and glossing is never "
            f"implicit (billed): run `lecturer redact -o {directory} --llm` first"
        )
        app.exit_code = 1
        return None
    app.log.info(f"no {variant} redactions yet; redacting first")
    extraction = _extract_phase(app, directory, None)
    if extraction is None:
        return None
    job = kind.job(
        extraction,
        directory,
        wanted,
        elocution_dir=_elocution_dir(app),
        log=app.log.info,
    )
    return _redact_phase(app, directory, job)
