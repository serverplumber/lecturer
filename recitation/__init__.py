"""Recite the redacted script aloud — the pipeline's final stage.

A ``Reciter`` turns one utterance into audio samples (or declines it, e.g.
a language the voice cannot speak); ``recite`` walks the script, breathes
between utterances, and writes one WAV per section into ``audio/``.
"""

import hashlib
import json
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

import numpy as np
import soundfile
import soxr

from extraction import Metadata
from recitation.fish import FishReciter
from recitation.kokoro import KokoroReciter
from recitation.lexicon import Lexicon, draft
from recitation.runner import Runner, RunnerError
from recitation.voices import VoicesError, load_voices
from redaction import Manner, Pause, Script, Utterance

__all__ = [
    "FishReciter",
    "KokoroReciter",
    "Lexicon",
    "Reciter",
    "Runner",
    "RunnerError",
    "VoicesError",
    "doubts",
    "draft",
    "load_voices",
    "publish",
    "recite",
]

# Breathing room between utterances, in seconds: a paragraph break gets a
# proper pause and a change of scene a long one, the pivot into or out of an
# aside a shorter one, and a line of dialogue and its "he said" barely any.
_PARAGRAPH_PAUSE = 0.6
_DIGRESSION_PAUSE = 0.35
_SHORT_PAUSE = 0.15
_SCENE_PAUSE = 2.0


class Reciter(Protocol):
    """Strategy interface — one implementation per TTS engine."""

    sample_rate: int
    fingerprint: str  # engine + settings; part of each section's signature

    # A reciter may also have ``begin()``, called before each section, and
    # ``finish()``, which returns what a person should check in it.

    def utter(self, utterance: Utterance) -> np.ndarray | None: ...


def recite(
    script: Script,
    directory: Path,
    reciter: Reciter,
    stem: Callable[[int, str], str],
    log: Callable[[str], None] = lambda message: None,
    skip: Callable[[str], bool] = lambda title: False,
    variant: str = "book",
) -> Path:
    """Write each section to ``audio/<variant>/NN_title.wav``.

    ``skip`` is asked per section title; skipped sections keep their index,
    so filenames always match ``sections/`` and ``redactions/`` regardless
    of what is spoken.

    Weaving variants are forks, not successors: the plain ``book`` and the
    footnote-woven ``glossed`` renderings live side by side, each in its
    own directory. Within a variant, each WAV carries a sidecar ``.sig``
    naming the reciter and hashing the section's utterances — a re-run
    keeps what is unchanged and overwrites what a new script, voice, or
    speed has made stale.
    """
    audio_dir = directory / "audio" / variant
    audio_dir.mkdir(parents=True, exist_ok=True)
    for index, section in enumerate(script.sections, start=1):
        if skip(section.title):
            log(f"skipping '{section.title}' (--sections overrides)")
            continue
        path = audio_dir / f"{stem(index, section.title)}.wav"
        sig_path = path.with_suffix(".sig")
        signature = _signature(section, reciter)
        if path.exists() and path.stat().st_size > 0 and _stamped(sig_path) == signature:
            log(f"kept '{section.title}' (unchanged)")
            continue
        if begin := getattr(reciter, "begin", None):
            begin()
        pieces: list[np.ndarray] = []
        previous: Utterance | None = None
        for utterance in section.utterances:
            audio = reciter.utter(utterance)
            if audio is None:
                continue
            if previous is not None:
                pieces.append(_pause(previous, utterance, reciter.sample_rate))
            pieces.append(audio)
            previous = utterance
        if not pieces:
            continue
        samples = np.concatenate(pieces)
        soundfile.write(path, samples, reciter.sample_rate, subtype="PCM_16")
        stamp = {"reciter": reciter.fingerprint, "sha256": signature}
        if (finish := getattr(reciter, "finish", None)) and (doubts := finish()):
            stamp["doubts"] = doubts
        sig_path.write_text(json.dumps(stamp, indent=1, ensure_ascii=False))
        log(f"recited '{section.title}': {len(samples) / reciter.sample_rate / 60:.1f} minutes")
    return audio_dir


def _stamped(sig_path: Path) -> str | None:
    """The signature recorded beside a WAV, or ``None`` if absent/unreadable."""
    try:
        return json.loads(sig_path.read_text())["sha256"]
    except (OSError, ValueError, KeyError):
        return None


def doubts(audio_dir: Path) -> dict[str, list[str]]:
    """What the reciter left for a person to check, by section file name."""
    found = {}
    for sig_path in sorted(audio_dir.glob("*.sig")):
        if listed := json.loads(sig_path.read_text()).get("doubts"):
            found[sig_path.stem] = listed
    return found


def _signature(section, reciter: Reciter) -> str:
    # Reciters with a lexicon contribute the digest of the entries this
    # section actually uses: editing an entry re-renders only its sections.
    # The digest joins the payload only when non-empty, so signatures of
    # lexicon-less audio stay stable across format evolution — a lesson
    # bought with one unplanned re-synthesis of the introduction.
    pointing = getattr(reciter, "lexicon_digest", None)
    lexicon = pointing(" ".join(u.text for u in section.utterances)) if pointing else ""
    payload = json.dumps(
        [
            reciter.fingerprint,
            *([lexicon] if lexicon else []),
            *((u.text, u.manner, u.lang, *_performance(u)) for u in section.utterances),
        ]
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def _performance(utterance: Utterance) -> list[dict[str, str]]:
    """What a signature adds for an utterance's performance, if it has any.

    Nothing when nothing is set, for the same reason as the lexicon digest;
    by name, so that ``speaker=es`` and ``spoken_in=es`` don't hash alike.
    """
    fields = {
        "speaker": utterance.speaker,
        "direction": utterance.direction,
        "spoken_in": utterance.spoken_in,
        "pause": utterance.pause,
    }
    present = {name: value for name, value in fields.items() if value}
    return [present] if present else []


def _pause(before: Utterance, after: Utterance, sample_rate: int) -> np.ndarray:
    if after.pause is Pause.SHORT:
        seconds = _SHORT_PAUSE
    elif after.pause is Pause.LONG:
        seconds = _SCENE_PAUSE
    elif Manner.DIGRESSION in (before.manner, after.manner):
        seconds = _DIGRESSION_PAUSE
    else:
        seconds = _PARAGRAPH_PAUSE
    return np.zeros(int(seconds * sample_rate), dtype=np.float32)


def publish(
    script: Script,
    directory: Path,
    stem: Callable[[int, str], str],
    log: Callable[[str], None] = lambda message: None,
    skip: Callable[[str], bool] = lambda title: False,
    variant: str = "book",
    metadata: Metadata | None = None,
    comment: str = "",
) -> Path | None:
    """Bind the recited sections: WAVs become Opus, plus an M3U playlist.

    Opus is transparent at speech bitrates and roughly a tenth of the WAV
    size; the playlist carries section titles and durations, in reading
    order. Conversion streams block-wise (a ninety-minute WAV must never
    sit in memory) and is skipped when the Opus is already newer than its
    WAV. ``metadata`` (the source document's own title/author/year/etc.,
    from :func:`extraction.read_metadata`) is embedded as tags in both the
    Opus files and the ``.m4b``; a re-run that only touches metadata leaves
    already-published files untouched, same as any other WAV-mtime gate.
    ``comment`` goes into the comment tag of both.
    Returns the playlist path, or ``None`` if nothing was published.
    """
    audio_dir = directory / "audio" / variant
    book_title = (metadata.title if metadata else None) or directory.resolve().name
    entries: list[tuple[Path, float, str]] = []
    reciters: set[str] = set()
    for index, section in enumerate(script.sections, start=1):
        if skip(section.title):
            continue
        wav = audio_dir / f"{stem(index, section.title)}.wav"
        if not wav.exists():
            continue
        opus = wav.with_suffix(".opus")
        if not opus.exists() or opus.stat().st_mtime < wav.stat().st_mtime:
            _convert(wav, opus, metadata, book_title, section.title, index, comment)
            log(
                f"bound '{section.title}': "
                f"{wav.stat().st_size >> 20} MB wav -> {opus.stat().st_size >> 20} MB opus"
            )
        entries.append((wav, soundfile.info(wav).duration, section.title))
        if reciter := _reciter_of(wav.with_suffix(".sig")):
            reciters.add(reciter)
    if not entries:
        return None
    playlist = audio_dir / f"{directory.resolve().name}_{variant}.m3u"
    lines = ["#EXTM3U"]
    lines += [f"# reciter: {reciter}" for reciter in sorted(reciters)]
    for wav, duration, title in entries:
        # Many players parse EXTINF in the IPTV dialect, where the display
        # title starts after the LAST comma — a comma inside the title eats
        # everything before it. The low-nine lookalike is parser-safe.
        safe = title.replace(",", "‚")  # noqa: RUF001
        lines += [f"#EXTINF:{round(duration)},{safe}", wav.with_suffix(".opus").name]
    playlist.write_text("\n".join(lines) + "\n")
    _bind_m4b(entries, audio_dir, directory, variant, log, metadata, book_title, comment)
    return playlist


def _bind_m4b(
    entries: list[tuple[Path, float, str]],
    audio_dir: Path,
    directory: Path,
    variant: str,
    log: Callable[[str], None],
    metadata: Metadata | None,
    book_title: str,
    comment: str,
) -> None:
    """One .m4b per variant — the universal audiobook: AAC with chapter atoms.

    Needs ffmpeg; quietly skipped without it (the Opus + playlist remain).
    Rebuilt only when a WAV is newer than the existing file.
    """
    if shutil.which("ffmpeg") is None:
        log("no ffmpeg on PATH; skipping the .m4b audiobook")
        return
    book = audio_dir / f"{directory.resolve().name}_{variant}.m4b"
    if book.exists() and all(book.stat().st_mtime >= wav.stat().st_mtime for wav, _, _ in entries):
        return
    concat = audio_dir / ".concat.txt"
    # stems come from slugify, so no quote-escaping gymnastics needed
    concat.write_text("".join(f"file '{wav.resolve().as_posix()}'\n" for wav, _, _ in entries))
    # Book and glossed variants share a title otherwise, indistinguishable
    # in a library view; only book (the plain rendering) gets the bare title.
    display_title = book_title if variant == "book" else f"{book_title} ({variant})"
    tags = [";FFMETADATA1", f"title={_escape_ffmetadata(display_title)}"]
    author = metadata.author if metadata else None
    if author:
        tags.append(f"artist={_escape_ffmetadata(author)}")
        tags.append(f"album_artist={_escape_ffmetadata(author)}")
    tags.append(f"album={_escape_ffmetadata(book_title)}")
    tags.append("genre=Audiobook")
    year = metadata.year if metadata else None
    if year:
        tags.append(f"date={_escape_ffmetadata(year)}")
        if metadata and metadata.publisher:
            tags.append(f"copyright={_escape_ffmetadata(f'{year} {metadata.publisher}')}")
    tags.append(f"comment={_escape_ffmetadata(comment)}")
    position = 0.0
    for _, duration, title in entries:
        tags += [
            "[CHAPTER]",
            "TIMEBASE=1/1000",
            f"START={round(position * 1000)}",
            f"END={round((position + duration) * 1000)}",
            f"title={_escape_ffmetadata(title)}",
        ]
        position += duration
    meta = audio_dir / ".chapters.txt"
    meta.write_text("\n".join(tags) + "\n", encoding="utf-8")
    partial = book.with_suffix(".m4b.part")
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat),
                "-i",
                str(meta),
                "-map_metadata",
                "1",
                "-map",
                "0:a",
                "-c:a",
                "aac",
                "-b:a",
                "64k",
                "-ac",
                "1",
                "-movflags",
                "+faststart",
                "-f",
                "mp4",
                str(partial),
            ],
            check=True,
        )
    finally:
        concat.unlink(missing_ok=True)
        meta.unlink(missing_ok=True)
    partial.rename(book)
    log(f"audiobook bound: {book.name} ({book.stat().st_size >> 20} MB, {len(entries)} chapters)")


def _reciter_of(sig_path: Path) -> str | None:
    try:
        return json.loads(sig_path.read_text())["reciter"]
    except (OSError, ValueError, KeyError):
        return None


# ffmpeg's FFMETADATA1 format reserves these characters; a literal one in a
# title (footnote em dashes never appear here, but an apostrophe-heavy
# chapter title like "Translator's Note" needs nothing escaped, "1484" or a
# stray "#"/";" would) must be backslash-escaped or it corrupts the file.
_FFMETADATA_ESCAPE = re.compile(r"([\\=;#\n])")


def _escape_ffmetadata(value: str) -> str:
    return _FFMETADATA_ESCAPE.sub(r"\\\1", value)


_OPUS_RATES = (8000, 12000, 16000, 24000, 48000)  # Fish's 44100 isn't one


def _convert(
    wav: Path,
    opus: Path,
    metadata: Metadata | None,
    book_title: str,
    title: str,
    track: int,
    comment: str,
) -> None:
    """WAV -> Opus, tagged with this section's place in the book.

    Attributes must be set before the first ``write`` — libsndfile bakes
    the Vorbis comment header in at that point for a streamed OGG write.
    """
    partial = opus.with_suffix(".opus.part")
    given = soundfile.info(wav).samplerate
    rate = given if given in _OPUS_RATES else max(_OPUS_RATES)
    with (
        soundfile.SoundFile(wav) as source,
        soundfile.SoundFile(
            partial,
            "w",
            samplerate=rate,
            channels=source.channels,
            format="OGG",
            subtype="OPUS",
        ) as sink,
    ):
        sink.title = title
        sink.album = book_title
        sink.tracknumber = str(track)
        sink.genre = "Audiobook"
        sink.software = "Lecturer"
        sink.comment = comment
        if metadata and metadata.author:
            sink.artist = metadata.author
        if metadata and metadata.year:
            sink.date = metadata.year
        resampler = soxr.ResampleStream(given, rate, source.channels) if rate != given else None
        while True:
            block = source.read(1 << 20, dtype="float32")
            last = not len(block)
            if resampler is not None:
                # The last, empty block lets out what the resampler was holding.
                block = resampler.resample_chunk(block, last=last)
            sink.write(block)
            if last:
                break
    partial.rename(opus)
