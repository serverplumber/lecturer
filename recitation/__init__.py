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
from collections.abc import Callable, Collection, Sequence
from pathlib import Path
from typing import Protocol

import numpy as np
import soundfile
import soxr

from extraction import Metadata
from recitation.fish import FishReciter
from recitation.kokoro import KokoroReciter
from recitation.lexicon import Lexicon, draft
from recitation.recordings import RecordingError, check_recording, play, voice_level
from recitation.runner import Runner, RunnerError
from recitation.tags import retag
from recitation.voices import VoicesError, load_voices
from redaction import Manner, Pause, Script, ScriptSection, Utterance

__all__ = [
    "FishReciter",
    "KokoroReciter",
    "Lexicon",
    "Reciter",
    "RecordingError",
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
# Silence before the first word of all, which many players clip as they start.
_LEAD_IN = 0.5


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
    opening: ScriptSection | None = None,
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

    An utterance with a recording of its own has that played, at the level of
    the voices around it, and never reaches the reciter.

    ``opening`` is read before the book, as a section of its own.
    """
    sections = _numbered(script, opening)
    spoken = [section for _, section in sections if not skip(section.title)]
    # All of them now, rather than hours in, at the first one that won't open.
    for clip in {u.clip for section in spoken for u in section.utterances if u.clip}:
        check_recording(clip)
    audio_dir = directory / "audio" / variant
    audio_dir.mkdir(parents=True, exist_ok=True)
    for index, section in sections:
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
        voices: list[np.ndarray] = []
        played: list[int] = []
        previous: Utterance | None = None
        for utterance in section.utterances:
            if utterance.clip is not None:
                audio = play(utterance.clip, reciter.sample_rate)
            else:
                audio = reciter.utter(utterance)
            if audio is None:
                continue
            if previous is not None:
                pieces.append(_pause(previous, utterance, reciter.sample_rate))
            if utterance.clip is not None:
                played.append(len(pieces))
            else:
                voices.append(audio)
            pieces.append(audio)
            previous = utterance
        if not pieces:
            continue
        if played and (usual := voice_level(voices)):
            for at in played:
                level = voice_level([pieces[at]]) or usual
                pieces[at] = np.clip(pieces[at] * (usual / level), -0.98, 0.98)
        if section is opening:
            pieces.insert(0, np.zeros(int(_LEAD_IN * reciter.sample_rate), dtype=np.float32))
        samples = np.concatenate(pieces)
        soundfile.write(path, samples, reciter.sample_rate, subtype="PCM_16")
        stamp = {"reciter": reciter.fingerprint, "sha256": signature}
        if (finish := getattr(reciter, "finish", None)) and (doubts := finish()):
            stamp["doubts"] = doubts
        sig_path.write_text(json.dumps(stamp, indent=1, ensure_ascii=False))
        log(f"recited '{section.title}': {len(samples) / reciter.sample_rate / 60:.1f} minutes")
    return audio_dir


def _numbered(script: Script, opening: ScriptSection | None) -> list[tuple[int, ScriptSection]]:
    """The sections with the numbers their files go by. The opening is 0, so
    that the book's own keep the numbers they have in ``redactions/``."""
    return [*([(0, opening)] if opening else []), *enumerate(script.sections, start=1)]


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
        "clip": hashlib.sha256(utterance.clip.read_bytes()).hexdigest() if utterance.clip else None,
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
    suffix: str = "",
    cover: bytes | None = None,
    comment: str = "",
    glossed_by: Sequence[str] = (),
    opening: ScriptSection | None = None,
) -> Path | None:
    """Bind the recited sections: WAVs become Opus, plus an M3U playlist.

    Opus is transparent at speech bitrates and roughly a tenth of the WAV
    size; the playlist carries section titles and durations, in reading
    order. Conversion streams block-wise (a ninety-minute WAV must never
    sit in memory) and is skipped when the Opus is already newer than its
    WAV. ``metadata`` (the book's title, author, year and publisher) is
    embedded as tags in both the Opus files and the ``.m4b``, and so is
    ``cover``, a JPEG or PNG. Files with other tags than these get new ones
    without being encoded again. ``suffix`` follows the title on the ``.m4b``, so that two
    readings of a book can be told apart in a library. ``comment`` goes
    into the comment tag of both, and ``glossed_by`` names the models
    credited beside the voice's own. ``opening`` is published before the
    book, if it was recited; only its title matters here.
    Returns the playlist path, or ``None`` if nothing was published.
    """
    audio_dir = directory / "audio" / variant
    metadata = metadata or Metadata()
    book_title = metadata.title or directory.resolve().name
    entries: list[tuple[Path, float, str]] = []
    tracks: list[int] = []
    reciters: set[str] = set()
    for index, section in _numbered(script, opening):
        if skip(section.title):
            continue
        wav = audio_dir / f"{stem(index, section.title)}.wav"
        if not wav.exists():
            continue
        entries.append((wav, soundfile.info(wav).duration, section.title))
        tracks.append(index)
        if reciter := _reciter_of(wav.with_suffix(".sig")):
            reciters.add(reciter)
    if not entries:
        return None
    tags = _tags(metadata, book_title, comment, _credit(glossed_by, reciters))
    retagged = 0
    for (wav, _, title), track in zip(entries, tracks, strict=True):
        opus = wav.with_suffix(".opus")
        own = {**tags, "title": title, "tracknumber": str(track)}
        if opus.exists() and opus.stat().st_mtime >= wav.stat().st_mtime:
            retagged += retag(opus, own, cover)
            continue
        _convert(wav, opus)
        retag(opus, own, cover)
        log(
            f"bound '{title}': "
            f"{wav.stat().st_size >> 20} MB wav -> {opus.stat().st_size >> 20} MB opus"
        )
    if retagged:
        log(f"new tags on {retagged} opus file(s)")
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
    book = audio_dir / f"{directory.resolve().name}_{variant}.m4b"
    _bind_m4b(entries, book, {**tags, "title": book_title + suffix}, cover, log)
    return playlist


# Names for what the audio signatures call the voices' models.
_VOICE_MODELS = {
    "kokoro:": "Kokoro-82M",
    "fish:drama3-small": "Fish Drama 3 Small",
    "fish:drama-3": "Fish Drama 3",
}


def _credit(glossed_by: Sequence[str], reciters: Collection[str]) -> str:
    """Who made the audiobook: "Lecturer, Claude Opus 5.6 and Kokoro-82M"."""
    voices = [
        next((name for start, name in _VOICE_MODELS.items() if reciter.startswith(start)), reciter)
        for reciter in sorted(reciters)
    ]
    *others, last = dict.fromkeys(["Lecturer", *glossed_by, *voices])
    return f"{', '.join(others)} and {last}" if others else last


def _tags(metadata: Metadata, book_title: str, comment: str, credit: str) -> dict[str, str]:
    """The tags every published file of a book shares, under the names Opus uses."""
    tags = {
        "album": book_title,
        "artist": metadata.author,
        "albumartist": credit,
        "genre": "Audiobook",
        "date": metadata.year,
        "comment": comment,
        "encoder": "Lecturer",
    }
    if metadata.year and metadata.publisher:
        tags["copyright"] = f"{metadata.year} {metadata.publisher}"
    return {name: value for name, value in tags.items() if value}


def _bind_m4b(
    entries: list[tuple[Path, float, str]],
    book: Path,
    tags: dict[str, str],
    cover: bytes | None,
    log: Callable[[str], None],
) -> None:
    """One .m4b per variant — the universal audiobook: AAC with chapter atoms.

    Needs ffmpeg; quietly skipped without it (the Opus + playlist remain).
    Rebuilt only when a WAV is newer than the existing file, and otherwise
    only retagged when its tags or cover are out of date.
    """
    if shutil.which("ffmpeg") is None:
        log("no ffmpeg on PATH; skipping the .m4b audiobook")
        return
    if book.exists() and all(book.stat().st_mtime >= wav.stat().st_mtime for wav, _, _ in entries):
        if retag(book, tags, cover):
            log(f"new tags on {book.name}")
        return
    concat = book.with_name(".concat.txt")
    # stems come from slugify, so no quote-escaping gymnastics needed
    concat.write_text("".join(f"file '{wav.resolve().as_posix()}'\n" for wav, _, _ in entries))
    lines = [";FFMETADATA1"]
    position = 0.0
    for _, duration, title in entries:
        lines += [
            "[CHAPTER]",
            "TIMEBASE=1/1000",
            f"START={round(position * 1000)}",
            f"END={round((position + duration) * 1000)}",
            f"title={_escape_ffmetadata(title)}",
        ]
        position += duration
    meta = book.with_name(".chapters.txt")
    meta.write_text("\n".join(lines) + "\n", encoding="utf-8")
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
    retag(book, tags, cover)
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


def _convert(wav: Path, opus: Path) -> None:
    """WAV -> Opus, at a rate Opus can hold."""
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
