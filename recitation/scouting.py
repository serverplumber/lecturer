"""Finds readers for the catalogue, in two open collections made from LibriVox.

LibriTTS-R holds volunteers reading novels in English, and MLS volunteers
reading in other languages. Both number people as LibriVox does, so someone
in both has recorded in two languages: the best voices for a character who
switches between them. Everything here is measured by software. Whether an
accent is what it claims, or someone is at home in both languages, is for a
listener to say.
"""

import io
import json
import re
import statistics
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import numpy as np

from recitation.casting import (
    MLS,
    MLS_NAMES,
    STOPPING,
    UNKNOWN,
    CastingError,
    Reader,
    Sample,
    as_reader,
    fetch,
    fetch_sample,
    samples,
)

_HUB = "https://huggingface.co"
_ABOUT = "parler-tts/libritts-r-filtered-speaker-descriptions"
_ABOUT_AT = "0ffbb79e07eaea6d9b191ac93a430f9264b3131d"
_SPLITS = {
    "clean": ("dev.clean", "test.clean", "train.clean.100", "train.clean.360"),
    "other": ("dev.other", "test.other", "train.other.500"),
}
_COLUMNS = (
    "speaker_id", "gender", "accent", "utterance_pitch_mean", "utterance_pitch_std",
    "speech_duration", "snr", "text", "id", "pesq",
)  # fmt: skip
_ACCENTS = {"fr": "French", "es": "Spanish", "it": "Italian", "de": "German"}
# Americans outnumber everyone else together, so only the liveliest are kept.
_AMERICANS = 200
_UNLABELLED = "Unindentified"  # as the collection spells it
_SURE = 0.8  # of a reader's clips given the same accent
_FEWEST = 8  # clips, before a reader's usual pitch means anything
_PLAIN = re.compile(r"[\"'“‘]?[A-Z][A-Za-z ,.;:'\"!?—\-“”‘’]*[.!?][\"'”’]?")  # noqa: RUF001
_BETWEEN = (158, 178)  # Hz: too close to tell a man from a woman by pitch
_AT_ONCE = 4


@dataclass(frozen=True)
class Stretch:
    """Rows that are all by one reader."""

    split: str
    first: int
    count: int


def english(cache: Path) -> tuple[list[Reader], dict[str, Reader], set[str]]:
    """The readers worth listing, everyone usable at all, and everyone there is."""
    import pyarrow.parquet as parquet

    said: dict[str, list[dict]] = defaultdict(list)
    for config, splits in _SPLITS.items():
        for split in splits:
            path = cache / f"{split}.parquet"
            if not path.exists():
                name = f"{config}/{split}-00000-of-00001.parquet"
                half = path.with_suffix(".part")
                half.write_bytes(fetch(f"{_HUB}/datasets/{_ABOUT}/resolve/{_ABOUT_AT}/{name}"))
                half.rename(path)
            for row, about in enumerate(
                parquet.read_table(path, columns=list(_COLUMNS)).to_pylist()
            ):
                if (about["utterance_pitch_mean"] or 0) > 50:
                    said[about["speaker_id"]].append(about | {"split": split, "row": row})
    everyone: dict[str, Reader] = {}
    sure = []
    for name, clips in said.items():
        accents = Counter(clip["accent"] for clip in clips if clip["accent"] != _UNLABELLED)
        if len(clips) < _FEWEST or (best := _best(clips)) is None:
            continue
        accent, count = accents.most_common(1)[0] if accents else (UNKNOWN, 0)
        pitch = statistics.median(clip["utterance_pitch_mean"] for clip in clips)
        everyone[name] = Reader(
            id=name,
            gender=clips[0]["gender"],
            accent=accent,
            pitch=round(pitch),
            life=round(statistics.median(map(_life, clips)), 2),
            split=best["split"],
            row=best["row"],
            clip=best["id"],
            seconds=round(best["speech_duration"], 1),
            text=best["text"],
        )
        if count / len(clips) >= _SURE:
            sure.append(everyone[name])
    listed = [reader for reader in sure if reader.accent != "American"]
    for gender in ("male", "female"):
        americans = [r for r in sure if r.accent == "American" and r.gender == gender]
        listed += sorted(americans, key=lambda reader: -reader.life)[:_AMERICANS]
    return listed, everyone, set(said)


def _life(clip: dict) -> float:
    return clip["utterance_pitch_std"] / clip["utterance_pitch_mean"]


def _best(clips: list[dict]) -> dict | None:
    """A clean, lively sentence or two at the reader's usual pitch."""
    usual = statistics.median(clip["utterance_pitch_mean"] for clip in clips)
    lively = statistics.median(map(_life, clips))
    good = [
        clip
        for clip in clips
        if 7 <= clip["speech_duration"] <= 14
        and clip["snr"] > 40
        and (clip["pesq"] or 0) > 3
        and abs(clip["utterance_pitch_mean"] / usual - 1) < 0.12
        and _PLAIN.fullmatch(clip["text"])
        and not re.search(r"chapter|librivox|section", clip["text"], re.IGNORECASE)
        and not re.search(r"\b[A-Z]{2,}", clip["text"])
    ]

    def merit(clip: dict) -> float:
        speech = 0.25 if re.search(r"[\"“!?]", clip["text"]) else 0
        return min(_life(clip) / lively, 1.6) + (clip["pesq"] - 3) * 0.6 + speech

    return max(good, key=merit, default=None)


def abroad(tongue: str, cache: Path) -> dict[str, list[Stretch]]:
    """Who reads in ``tongue``, and where in the collection they are.

    The audio is 13 to 29 GB a language, but each file starts every hundred
    rows with who is speaking, and that is all this reads.
    """
    path = cache / f"{tongue}.json"
    if path.exists():
        return {
            name: [Stretch(**stretch) for stretch in stretches]
            for name, stretches in json.loads(path.read_text()).items()
        }
    listed = json.loads(
        fetch(f"{_HUB}/api/datasets/{MLS}/tree/main/{MLS_NAMES[tongue]}?recursive=true")
    )
    files = sorted(
        (entry["path"], entry["size"])
        for entry in listed
        if re.search(r"/(dev|test|train)-\d+-of-\d+\.parquet$", entry["path"])
    )
    if not files:
        raise CastingError(f"the {MLS_NAMES[tongue]} collection isn't where it was")
    with ThreadPoolExecutor(2 * _AT_ONCE) as pool:
        speakers = list(pool.map(lambda file: _speakers(*file), files))
    found: dict[str, list[Stretch]] = defaultdict(list)
    before: Counter[str] = Counter()
    for (name, _size), runs in zip(files, speakers, strict=True):
        split = name.rsplit("/", 1)[1].split("-")[0]
        for speaker, count in runs:
            found[speaker].append(Stretch(split, before[split], count))
            before[split] += count
    path.write_text(
        json.dumps({name: [asdict(run) for run in runs] for name, runs in found.items()})
    )
    return dict(found)


def _speakers(name: str, size: int) -> list[tuple[str, int]]:
    """Who speaks in one file, in order, and for how many rows."""
    import pyarrow.parquet as parquet

    url = f"{_HUB}/datasets/{MLS}/resolve/main/{name}"
    file = parquet.ParquetFile(io.BufferedReader(_Remote(url, size), 1 << 17))
    column = next(
        index
        for index in range(file.metadata.num_columns)
        if file.metadata.schema.column(index).path == "speaker_id"
    )
    runs: list[tuple[str, int]] = []

    def add(speaker: str, count: int) -> None:
        if runs and runs[-1][0] == speaker:
            count += runs.pop()[1]
        runs.append((speaker, count))

    for number in range(file.metadata.num_row_groups):
        group = file.metadata.row_group(number)
        about = group.column(column).statistics
        if about is not None and about.has_min_max and about.min == about.max:
            add(str(about.min), group.num_rows)
            continue
        for speaker in file.read_row_group(number, ["speaker_id"]).column(0).to_pylist():
            add(str(speaker), 1)
    return runs


class _Remote(io.RawIOBase):
    """A file on the web, of which only the parts asked for are fetched."""

    def __init__(self, url: str, size: int) -> None:
        self._url, self._size, self._at = url, size, 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._at

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        start = {io.SEEK_SET: 0, io.SEEK_CUR: self._at, io.SEEK_END: self._size}[whence]
        self._at = start + offset
        return self._at

    def readinto(self, buffer) -> int:
        end = min(self._size, self._at + len(buffer))
        if self._at >= end:
            return 0
        data = fetch(self._url, {"Range": f"bytes={self._at}-{end - 1}"})
        buffer[: len(data)] = data
        self._at += len(data)
        return len(data)


def bilingual(reader: Reader, tongue: str, stretches: list[Stretch]) -> Reader | None:
    """``reader``, with a clip of them in ``tongue`` as well."""
    found = _sample(reader.id, tongue, stretches)
    return replace(reader, also=found) if found else None


def native(name: str, tongue: str, stretches: list[Stretch]) -> Reader | None:
    """Somebody who only reads in ``tongue``: their sex is told from their pitch."""
    sample = _sample(name, tongue, stretches)
    if sample is None:
        return None
    audio, rate = fetch_sample(sample)
    pitch, life = _pitch(audio, rate)
    if pitch < 80 or _BETWEEN[0] <= pitch <= _BETWEEN[1]:
        return None
    return Reader(
        id=name,
        gender="male" if pitch < _BETWEEN[0] else "female",
        accent=_ACCENTS[tongue],
        pitch=round(pitch),
        life=round(life, 2),
        split=sample.split,
        row=sample.row,
        clip=sample.clip,
        seconds=round(len(audio) / rate, 1),
        text=sample.text,
        tongue=tongue,
    )


def _sample(name: str, tongue: str, stretches: list[Stretch]) -> Sample | None:
    """A clip from the middle of the most they recorded in one go."""
    for run in sorted(stretches, key=lambda run: -run.count)[:3]:
        if found := samples(tongue, run.split, run.first + run.count // 2, name):
            return max(found, key=lambda sample: len(sample.text))
        if found := samples(tongue, run.split, run.first, name):
            return max(found, key=lambda sample: len(sample.text))
    return None


def _pitch(audio: np.ndarray, rate: int) -> tuple[float, float]:
    """The usual pitch in Hz, and how much it moves as a fraction of that."""
    found = []
    low, high = rate // 400, rate // 75
    size = rate // 16
    for start in range(0, min(len(audio), 12 * rate) - size, 2 * size):
        window = audio[start : start + size]
        if np.sqrt(np.mean(window**2)) < 0.02:
            continue
        window = window - window.mean()
        likeness = np.correlate(window, window, "full")[size - 1 :]
        lag = low + int(likeness[low:high].argmax())
        if likeness[lag] > 0.5 * likeness[0]:
            found.append(rate / lag)
    if len(found) < 10:
        return 0.0, 0.0
    usual = float(np.median(found))
    return usual, float(np.std(np.clip(found, usual * 0.6, usual * 1.6)) / usual)


def each[T](
    work: Callable[[T], Reader | None], wanted: Iterable[T]
) -> Iterator[Reader | CastingError | None]:
    """Several at a time, as they are done; one that can't be fetched doesn't
    stop the rest, and stopping early drops whatever hasn't been started."""

    def attempt(item: T) -> Reader | CastingError | None:
        try:
            return work(item)
        except CastingError as error:
            return error

    STOPPING.clear()
    pool = ThreadPoolExecutor(_AT_ONCE)
    try:
        for done in as_completed([pool.submit(attempt, item) for item in wanted]):
            yield done.result()
    finally:
        STOPPING.set()
        pool.shutdown(cancel_futures=True)
        STOPPING.clear()


def load(path: Path) -> dict[str, Reader]:
    if not path.exists():
        return {}
    return {entry["id"]: as_reader(entry) for entry in json.loads(path.read_text())}


def save(path: Path, listed: Iterable[Reader]) -> None:
    """One reader a line, leaving out whatever has nothing to say."""
    lines = []
    for reader in listed:
        entry = asdict(reader)
        optional = {"speaks", "heard", "local", "avoid", "also"}
        kept = {key: value for key, value in entry.items() if key not in optional or value}
        lines.append(json.dumps(kept, ensure_ascii=False))
    path.parent.mkdir(parents=True, exist_ok=True)
    half = path.with_suffix(".part")
    half.write_text("[\n" + ",\n".join(lines) + "\n]\n")
    half.rename(path)
