"""Recites through Fish Audio's Drama 3, one voice at a time.

Fish samples its audio, so it can drop words, stop dead or read three words
as if they were a whole speech. Each passage is therefore checked by what can
be measured, retaken with another seed when it looks wrong, and kept on disk
with its seed, so one bad line never costs a whole section.

Each request holds one speaker. Given several, the small model we run dropped
78 to 234 words of 322 in trials; given one, it dropped a single word.
"""

import hashlib
import json
import re
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile

from recitation.arpabet import arpabet
from recitation.lexicon import Lexicon
from recitation.runner import Runner
from recitation.voices import NARRATOR, Voice
from redaction import Utterance

_PASSAGE = 300  # characters; the most Fish's own service gives the model
_TAKES = 4
_FRAMES = 21.5  # per second of audio, which is how the model counts length

# What 216 clips of a trial story measured, with room to spare: 0.08 seconds a
# letter is usual, and the takes that had lost words fell under 0.05.
_FASTEST, _SLOWEST, _ALLOWANCE = 0.045, 0.2, 1.0
_DEAD_AIR = 2.0
_QUIET_DB = 4.5
# Three words sent alone ("the girl said") are read some 2 to 5 dB too quietly,
# whether or not the model hears what came before.
_TAG = 25  # letters
_ENOUGH = 5  # takes of a voice before its usual level means anything

_LEVEL = 0.07
_FLOOR = 0.01
_POSSESSIVE = re.compile(r"(?P<last>[A-Z]+[012]?)<\|phoneme_end\|>['’]s\b")  # noqa: RUF001
_HISSING = {"S", "Z", "SH", "ZH", "CH", "JH"}
_VOICELESS = {"P", "T", "K", "F", "TH"}
_SENTENCE = re.compile(r".*?(?:[.!?…]+[\"'”’)\]]*(?:\s+|$)|$)", re.DOTALL)  # noqa: RUF001
_CLAUSE = re.compile(r".*?(?:[,;:—]+[\"'”’]*\s*|\s+|$)", re.DOTALL)  # noqa: RUF001


@dataclass
class _Take:
    samples: np.ndarray  # trimmed, and at the level the model gave it
    faults: list[str]
    level: float


class FishReciter:
    sample_rate = 44100

    def __init__(
        self,
        runner: Runner,
        voices: dict[str, Voice],
        takes: Path,
        *,
        model: str,
        lexicon: Lexicon | None = None,
        notes: bool = False,
        log: Callable[[str], None] = lambda message: None,
    ) -> None:
        self._runner, self._voices, self._takes = runner, voices, takes
        self._model, self._lexicon, self._notes, self._log = model, lexicon, notes, log
        cast = json.dumps(
            sorted((name, voice.digest, *voice.speaks) for name, voice in voices.items())
        )
        digest = hashlib.sha256(cast.encode()).hexdigest()[:12]
        self.fingerprint = f"fish:{model}:{digest}" + (":notes" if notes else "")
        self._levels: dict[str, list[float]] = defaultdict(list)
        self._said: Counter[tuple[str, str]] = Counter()
        self.skipped: Counter[str] = Counter()
        self._uncast: Counter[str] = Counter()
        self._doubts: list[str] = []
        self.unpronounced: set[str] = set()
        self.retaken = 0

    def begin(self) -> None:
        """A new section: repeated lines are counted afresh, so that which take
        a line gets never depends on the sections before it."""
        self._said.clear()
        self._uncast.clear()
        self._doubts = []

    def finish(self) -> list[str]:
        """What a person should listen to in the section just read."""
        return [
            f"No voice for {name}: the narrator read {count} line(s)."
            for name, count in self._uncast.most_common()
        ] + self._doubts

    def utter(self, utterance: Utterance) -> np.ndarray | None:
        name = utterance.speaker or NARRATOR
        if name not in self._voices:
            self._uncast[name] += 1
            name = NARRATOR
        voice = self._voices[name]
        pieces: list[np.ndarray] = []
        for number, passage in enumerate(_passages(utterance.text)):
            if pieces:
                pieces.append(np.zeros(int(0.15 * self.sample_rate), dtype=np.float32))
            note = utterance.direction if self._notes and number == 0 else None
            pieces.append(self._read(voice, passage, note, utterance.lang))
        return np.concatenate(pieces) if pieces else None

    def lexicon_digest(self, text: str) -> str:
        """Hook for the audio signature; see ``recite``."""
        return self._lexicon.digest_for(text) if self._lexicon is not None else ""

    def _read(self, voice: Voice, passage: str, note: str | None, lang: str) -> np.ndarray:
        """The first take with nothing wrong with it, or else the least bad."""
        text = (f"[{_plain(note)}] " if note else "") + self._pronounced(
            passage, {*voice.speaks, lang}
        )
        repeat = self._said[voice.name, text]
        self._said[voice.name, text] += 1
        letters = sum(char.isalnum() for char in passage)
        takes = []
        for attempt in range(_TAKES):
            # A line said again gets a take of its own, as a reader would give it.
            take = self._take(voice, text, letters, seed=11 + 100 * repeat + attempt)
            takes.append(take)
            if not take.faults:
                break
        best = min(takes, key=lambda take: (not take.level, len(take.faults), -len(take.samples)))
        self.retaken += len(takes) - 1
        if best.faults:
            self._doubts.append(f"{', '.join(best.faults).capitalize()}: {passage[:80]}")
        self._levels[voice.name].append(best.level)
        usual = float(np.median(self._levels[voice.name]))
        if voice.name == NARRATOR and letters < _TAG and best.level:
            usual = best.level
        return np.clip(best.samples * (_LEVEL / usual if usual else 1.0), -0.98, 0.98)

    def _take(self, voice: Voice, text: str, letters: int, seed: int) -> _Take:
        reference = [{"text": voice.text, "audio_path": str(voice.clip)}]
        # Enough for the slowest reading worth keeping, so a runaway costs little.
        longest = _SLOWEST * letters + _ALLOWANCE + _DEAD_AIR
        options: dict[str, object] = {
            "multi_reference_cond": json.dumps(reference),
            "text_chunk_size": 2000,
            "max_tokens": int(longest * _FRAMES),
        }
        key = json.dumps([self._model, voice.digest, text, options["max_tokens"], seed])
        path = self._takes / f"{hashlib.sha256(key.encode()).hexdigest()[:24]}.flac"
        if path.exists():
            samples, _rate = soundfile.read(path, dtype="float32")
        else:
            samples, rate = self._runner.speak(text, options, seed)
            if rate != self.sample_rate:
                raise ValueError(f"expected {self.sample_rate} Hz from Fish, got {rate}")
            self._takes.mkdir(parents=True, exist_ok=True)
            half = path.with_suffix(".part")
            soundfile.write(half, samples, rate, format="FLAC")
            half.rename(path)
            about = {"voice": voice.name, "seed": seed, "text": text}
            path.with_suffix(".json").write_text(json.dumps(about, ensure_ascii=False) + "\n")
        return self._judge(voice, samples, letters, longest)

    def _judge(self, voice: Voice, samples: np.ndarray, letters: int, longest: float) -> _Take:
        loud = np.flatnonzero(np.abs(samples) > _FLOOR)
        if not len(loud):
            return _Take(samples[:0], ["silent"], 0.0)
        seconds = (loud[-1] - loud[0]) / self.sample_rate
        faults = []
        if len(samples) / self.sample_rate >= longest - 0.2:
            faults.append("ran on")
        elif seconds > _SLOWEST * letters + _ALLOWANCE:
            faults.append("too long")
        if seconds < _FASTEST * letters:
            faults.append("too short, so words are missing")
        if np.diff(loud).max(initial=0) / self.sample_rate > _DEAD_AIR:
            faults.append("a long silence")
        margin = int(0.03 * self.sample_rate)
        trimmed = samples[max(0, loud[0] - margin) : loud[-1] + 2 * margin]
        level = float(np.sqrt(np.mean(trimmed**2)))
        usual = self._levels[voice.name]
        if len(usual) >= _ENOUGH and 20 * np.log10(level / np.median(usual)) < -_QUIET_DB:
            faults.append("much quieter than usual")
        return _Take(trimmed, faults, level)

    def _pronounced(self, passage: str, known: set[str]) -> str:
        """The passage with the lexicon's words spelt out in Arpabet, except
        those from a language the voice, or the line, is in already."""
        if self._lexicon is None:
            return passage
        sounded = "".join(
            text if entry and entry.get("from") in known else self._sounded(text, entry)
            for text, entry in self._lexicon.pointed(passage)
        )
        return _POSSESSIVE.sub(_possessed, sounded)

    def _sounded(self, text: str, entry: dict | None) -> str:
        if entry is None:
            return text
        if "ipa" in entry and (sounds := arpabet(entry["ipa"])):
            return f"<|phoneme_start|>{sounds}<|phoneme_end|>"
        if "as" in entry:
            return entry["as"]
        self.unpronounced.add(text)
        return text


def _possessed(match: re.Match[str]) -> str:
    """Bring the "'s" after a spelt-out name inside it, as the sound it makes."""
    last = match["last"]
    ending = "IH0 Z" if last in _HISSING else "S" if last in _VOICELESS else "Z"
    return f"{last} {ending}<|phoneme_end|>"


def _plain(note: str) -> str:
    """A bracket inside a direction would end it early, and the rest be read aloud."""
    return re.sub(r"[\[\]<>|]", " ", note).strip()


def _passages(text: str) -> list[str]:
    """``text`` cut at sentence ends, and only inside a sentence too long to send."""
    passages = [""]
    for sentence in _SENTENCE.findall(text):
        parts = [sentence] if len(sentence) <= _PASSAGE else _CLAUSE.findall(sentence)
        for part in parts:
            if passages[-1] and len(passages[-1]) + len(part) > _PASSAGE:
                passages.append("")
            passages[-1] += part
    return [passage.strip() for passage in passages if any(char.isalnum() for char in passage)]
