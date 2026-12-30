"""The pipeline phases, shared by more than one verb.

Each ``_*_phase`` function runs one stage of extract -> redact -> recite ->
publish and logs its own summary; verbs in ``lecturer.controllers`` call
these rather than reimplementing the phase logic per command.
"""

import re
from collections import Counter
from pathlib import Path

from extraction import Extraction, Metadata, UnsupportedFormatError, extract
from kinds import Job, KindError, Reading, TextType, load_type, reading_named, variant_named
from lecturer.figures import FIGURES, FiguresError, settle_figures, speak_pictures
from lecturer.io import (
    ScriptError,
    read_redactions,
    write_redactions,
    write_review,
    write_sections,
)
from lecturer.metadata import (
    MetadataError,
    draft_cover,
    draft_metadata,
    load_cover,
    load_metadata,
)
from lecturer.opening import OPENING, opening
from lecturer.workdir import METADATA_FILE, WORKING_TEXT, prepare_workdir, section_stem
from redaction import (
    PROVIDERS,
    ProviderError,
    Script,
    ScriptSection,
    find_notation,
    price_tokens,
)
from redaction.dialogue import CastError
from redaction.ledger import Ledger
from redaction.providers import AnthropicProvider, model_name
from redaction.usage import append_usage, load_usage

_FISH_MODEL = "~/.cache/lecturer/drama-3/drama-3-backbone-8bit-experts-Q2_K.gguf"
_DEFAULT_ELOCUTION_DIR = Path.home() / ".config" / "lecturer" / "elocution"
_DEFAULT_COMPANY_DIR = Path.home() / ".local" / "share" / "lecturer" / "company"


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
    if draft_metadata(directory):
        app.log.info(f"the audio's tags will come from {directory / METADATA_FILE}: check the year")
    if cover := draft_cover(directory):
        app.log.info(f"the book's cover is in {cover}: replace it if you have a better one")
    if figures.total:
        app.log.info(
            f"{figures.total} picture(s) in {directory / FIGURES}: {figures.breaks} taken as "
            f"scene breaks, {figures.waiting} with nothing to say in their place"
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
    engine: str = "kokoro",
    voice: str = "af_kore+af_aoede",
    speed: float = 1.0,
    notes: bool = False,
):
    # Imported here so runs that stop at text never load onnxruntime.
    from recitation import KokoroReciter, Lexicon, RecordingError, RunnerError, VoicesError, recite

    lexicon = Lexicon.load(directory / "lexicon.json")
    if lexicon is not None:
        app.log.info(f"lexicon: {len(lexicon.entries)} pronunciation entries")
    reading = reading_named(load_type(directory), variant)
    try:
        credits = opening(
            _metadata(directory),
            engine,
            _models(directory, reading, "cast_usage.jsonl", "gloss_usage.jsonl"),
            reading.model_role,
        )
        if engine == "fish":
            reciter = _fish(app, directory, lexicon, notes=notes)
        else:
            reciter = KokoroReciter(voice=voice, speed=speed, lexicon=lexicon, log=app.log.info)
        audio_dir = recite(
            script,
            directory,
            reciter,
            stem=section_stem,
            log=app.log.info,
            skip=skip,
            variant=variant,
            opening=credits,
        )
    except (MetadataError, RecordingError, RunnerError, VoicesError) as error:
        app.log.error(str(error))
        app.exit_code = 1
        return
    if engine == "fish":
        _report_fish(app, reciter, audio_dir)
    silenced = ", ".join(f"{lang} ({count})" for lang, count in reciter.skipped.most_common())
    app.log.info(f"audio in {audio_dir}" + (f"; left unspoken: {silenced}" if silenced else ""))


def _metadata(directory: Path) -> Metadata:
    """What ``metadata.toml`` says, drafted first for a book that has none."""
    if draft_metadata(directory):
        draft_cover(directory)
    return load_metadata(directory)


def _models(directory: Path, reading: Reading, *records: str) -> list[str]:
    """The models that worked on a reading's script, by the usage they left."""
    if not reading.variant.billed:
        return []
    usage = [run for record in records for run in load_usage(directory / record)]
    return list(dict.fromkeys(model_name(run.provider_label) for run in usage))


def _company_dir(app) -> Path:
    """Where the company of readers is kept (``recitation.company``).

    Not beside the sigla canon in ``~/.config``: it holds recordings.
    """
    value = app.config.get("lecturer", "company_dir", fallback=None)
    return Path(value).expanduser() if value else _DEFAULT_COMPANY_DIR


def _fish(app, directory: Path, lexicon, *, notes: bool, voices=None):
    """Fish, by way of the program and model named in ``lecturer.conf``."""
    from recitation import FishReciter, Runner, load_voices

    voices = load_voices(directory) if voices is None else voices
    server = app.config.get("lecturer", "audiocpp_server", fallback=None)
    model = Path(app.config.get("lecturer", "fish_model", fallback=_FISH_MODEL)).expanduser()
    runner = Runner(Path(server).expanduser().resolve() if server else None, model, app.log.info)
    return FishReciter(
        runner,
        voices,
        directory / "audio" / "takes",
        model=model.stem,
        lexicon=lexicon,
        notes=notes,
        log=app.log.info,
    )


def _report_fish(app, reciter, audio_dir: Path) -> None:
    """Counts for the terminal; the lines themselves go in ``review.md``, since
    quoting them here could give the story away."""
    from recitation import doubts

    if reciter.retaken:
        app.log.info(f"{reciter.retaken} passage(s) retaken")
    if reciter.unpronounced:
        words = ", ".join(sorted(reciter.unpronounced))
        app.log.warning(f"lexicon entries Fish can't use, read as written: {words}")
    found = doubts(audio_dir)
    review = audio_dir / "review.md"
    lines = ["# To listen to", "", "Lines the reciter is still unsure of after every retake."]
    for stem, listed in found.items():
        lines += ["", f"## {stem}", "", *(f"- {doubt}" for doubt in listed)]
    review.write_text("\n".join(lines if found else ["# Nothing to listen to"]) + "\n")
    if found:
        app.log.warning(f"{sum(map(len, found.values()))} thing(s) to check: see {review}")


def _publish_phase(app, directory: Path, script: Script, variant: str, *, skip):
    from recitation import PublishError, publish

    kind = load_type(directory)
    try:
        metadata, cover = _metadata(directory), load_cover(directory, app.log.info)
        reading = reading_named(kind, variant)
        playlist = publish(
            script,
            directory,
            stem=section_stem,
            log=app.log.info,
            skip=skip,
            variant=variant,
            metadata=metadata,
            suffix=reading.suffix,
            cover=cover,
            comment=" ".join(filter(None, (kind.comment, metadata.comment))),
            glossed_by=_models(directory, reading, "gloss_usage.jsonl"),
            opening=ScriptSection(OPENING, []),
        )
    except (MetadataError, PublishError) as error:
        app.log.error(str(error))
        app.exit_code = 1
        return
    if playlist is None:
        app.log.warning("nothing to publish: no recited sections found")
    else:
        app.log.info(f"playlist ready: {playlist}")


def _performance(app, directory: Path) -> Script | None:
    """The script of the reading ``--variant`` names, ready to be spoken."""
    kind = load_type(directory)
    try:
        reading = reading_named(kind, app.pargs.variant)
        script = _ensure_redactions(app, directory, reading.variant.name)
        if script is None:
            return None
        performed = kind.perform(script, reading, directory)
        # Publish has no such option, and only wants the titles.
        describe = getattr(app.pargs, "descriptions", True)
        return speak_pictures(performed, directory, describe=describe)
    except (KindError, CastError, FiguresError) as error:
        app.log.error(str(error))
        app.exit_code = 1
        return None


def _ensure_redactions(app, directory: Path, variant: str | None = None) -> Script | None:
    """The variant's script, redacting first when it doesn't exist yet.

    Free deterministic variants are built on demand — the deps do their
    magic. A billed one costs tokens and judgement, so it is never built
    implicitly: run ``redact --llm`` yourself.
    """
    kind = load_type(directory)
    variant = variant or getattr(app.pargs, "variant", kind.default.name)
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
