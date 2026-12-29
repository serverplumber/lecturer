"""Hearing the whole cast side by side, to find voices too alike to tell apart."""

import itertools
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile
from cement import Controller

from kinds import KindError
from kinds.fiction import GLOSSED
from lecturer.arguments import _OUTPUT_ARGUMENT
from lecturer.controllers.audition import (
    _HOME,
    _Booth,
    _Call,
    _foreign,
    _key,
    _player,
    _playing,
    _Studio,
    _to_read,
)
from lecturer.controllers.voices import parts_to_play
from lecturer.figures import FiguresError
from lecturer.io import read_redactions
from lecturer.phases import _company_dir, _fish
from lecturer.workdir import _existing_workdir
from recitation import Lexicon, RunnerError, VoicesError
from recitation.casting import CastingError, Part, readers
from recitation.company import load_company
from recitation.likeness import ALIKE, RATHER, Profile, apart, profile
from recitation.voices import Voice, current_reader, load_voices
from redaction.dialogue import CastError

_PARTS = 20
_MAIN = 8  # parts whose readers nobody else is offered
_NEARBY = 4  # lines apart, for two people to be talking to each other
_OFTEN = 10  # exchanges
_BETWEEN = 0.5  # seconds between two voices played back to back
_SEXES = ("female", "male")
_WOMAN = 165  # Hz and up, when neither the catalogue nor the cast says
_WORDS = {"female": "woman", "male": "man"}
_KEYS = {
    "j": "next voice",
    "k": "previous voice",
    "a": "again",
    "b": "back to back with the voice most like it",
    "c": "change this voice: audition others for the part",
    "q": "finish",
}


@dataclass
class _Heard:
    """One voice, and every part it reads."""

    parts: list[Part]
    voice: Voice
    recording: Path
    profile: Profile
    sex: str

    @property
    def name(self) -> str:
        return ", ".join(part.id for part in self.parts)


class AuditionReview(Controller):
    class Meta:
        label = "audition-review"
        stacked_on = "base"
        stacked_type = "nested"
        help = "(fiction) hear the cast side by side, to change voices too alike"
        description = (
            "Play the voices as they are cast, women then men, each from the lowest to the "
            "highest, so that the ones easiest to confuse come together. Says which sound "
            "alike, by measurement, and whether they talk to each other. The first time, "
            "it records whoever hasn't been auditioned. Costs nothing."
        )
        arguments = [
            _OUTPUT_ARGUMENT,
            (
                ["--parts"],
                {
                    "help": f"how many of the biggest parts to hear (default {_PARTS})",
                    "type": int,
                    "default": _PARTS,
                    "metavar": "N",
                },
            ),
        ]

    def _default(self):
        directory = _existing_workdir(self.app)
        if directory is None:
            return
        try:
            self._review(directory)
        except (
            CastError,
            CastingError,
            FiguresError,
            KindError,
            RunnerError,
            VoicesError,
        ) as error:
            self.app.log.error(str(error))
            self.app.exit_code = 1

    def _review(self, directory: Path) -> None:
        home = _company_dir(self.app)
        everyone, spoken = parts_to_play(directory)
        parts = everyone[: self.app.pargs.parts]
        lexicon = Lexicon.load(directory / "lexicon.json")
        lines = {part.id: _to_read(spoken[part.id], lexicon) for part in parts}
        voices: dict[str, Voice] = {}
        fish = _fish(self.app, directory, lexicon, notes=False, voices=voices)
        studio = _Studio(directory / _HOME, fish, voices, lines)
        heard = _hear(directory, home, parts, studio)
        if not sys.stdin.isatty():
            self.app.log.info(
                f"{len(heard)} voice(s) recorded; run this in a terminal to hear them"
            )
            return
        player = _player()
        together = _exchanges(directory, everyone)
        _summary(heard, together)
        at, play = 0, True
        with tempfile.TemporaryDirectory(prefix="lecturer-review-") as scratch:
            pair = Path(scratch) / "pair.wav"
            recording: Path | None = heard[at].recording
            while True:
                now = heard[at]
                likest = _likest(now, heard)
                if play:
                    _introduce(at, heard, likest, together, spoken)
                key = _ask(player, recording)
                play, recording = True, None
                if key == "q":
                    return
                if key == "b":
                    play = False
                    if likest is None:
                        print("There is no other voice of the same sex.")
                        continue
                    print(f"{now.name}, then {likest.name}.")
                    _join(pair, now.recording, likest.recording)
                    recording = pair
                    continue
                if key == "c":
                    part = now.parts[0]
                    print(f"\nOther voices for {now.name}.")
                    call = _Call(directory, home, everyone, _MAIN)
                    offers = call.candidates(part)
                    studio.expect(part.id, [])
                    foreign = _foreign(lines[part.id], lexicon)
                    count = len(spoken[part.id])
                    _Booth(call, studio, player, part, offers, count, foreign).choose()
                    heard = _hear(directory, home, parts, studio)
                    at = next(i for i, voice in enumerate(heard) if part in voice.parts)
                    print("\nBack to the review.")
                elif key in "jk":
                    at = (at + (1 if key == "j" else -1)) % len(heard)
                recording = heard[at].recording


def _hear(directory: Path, home: Path, parts: list[Part], studio: _Studio) -> list[_Heard]:
    """Every voice in these parts, recorded and in the order they are played."""
    voices = load_voices(directory)
    known = {reader.id: reader for reader in readers()} | load_company(home)
    shared: dict[str, list[Part]] = {}
    for part in parts:
        if part.id in voices:
            shared.setdefault(voices[part.id].digest, []).append(part)
    missing = sum(
        not studio.has_cast(group[0].id, voices[group[0].id]) for group in shared.values()
    )
    if missing:
        print(f"Recording {missing} voice(s) not heard yet, about half a minute each.", flush=True)
    heard = []
    for group in shared.values():
        first = group[0]
        path = studio.record_cast(first.id, voices[first.id])
        samples, rate = soundfile.read(path, dtype="float32")
        reader = current_reader(directory, first.id, known)
        about = profile(samples, rate)
        sex = (reader.gender if reader else first.gender).lower()
        if sex not in _SEXES:
            sex = "female" if about.pitch >= _WOMAN else "male"
        heard.append(_Heard(group, voices[first.id], path, about, sex))
    if not heard:
        raise CastingError("nobody has a voice yet: run `lecturer draft-voices`")
    return sorted(heard, key=lambda one: (_SEXES.index(one.sex), one.profile.pitch))


def _likest(one: _Heard, heard: list[_Heard]) -> _Heard | None:
    others = [
        (apart(one.profile, other.profile), place)
        for place, other in enumerate(heard)
        if other is not one and other.sex == one.sex
    ]
    return heard[min(others)[1]] if others else None


def _exchanges(directory: Path, everyone: list[Part]) -> Counter[frozenset[str]]:
    """How often two people speak within a few lines of each other."""
    script = read_redactions(directory, GLOSSED.name)
    names = {part.id for part in everyone}
    narrator = everyone[0].id
    counts: Counter[frozenset[str]] = Counter()
    for section in script.sections if script else ():
        said = [u.speaker if u.speaker in names else narrator for u in section.utterances]
        for place, speaker in enumerate(said):
            near = set(said[place + 1 : place + 1 + _NEARBY]) - {speaker}
            counts.update(frozenset((speaker, other)) for other in near)
    return counts


def _meetings(one: _Heard, other: _Heard, together: Counter[frozenset[str]]) -> int:
    return sum(together[frozenset((a.id, b.id))] for a in one.parts for b in other.parts)


def _how_alike(one: _Heard, other: _Heard) -> str:
    distance = apart(one.profile, other.profile)
    return "very alike" if distance < ALIKE else "rather alike" if distance < RATHER else ""


def _summary(heard: list[_Heard], together: Counter[frozenset[str]]) -> None:
    """The pairs worth comparing first: alike, and heard within a few lines of each other."""
    pairs = [
        (one, other)
        for one, other in itertools.combinations(heard, 2)
        if one.sex == other.sex and _how_alike(one, other) and _meetings(one, other, together)
    ]
    pairs.sort(key=lambda pair: -_meetings(*pair, together))
    if not pairs:
        print(f"\n{len(heard)} voices. Nobody who shares a scene measures alike.")
        return
    print(f"\n{len(heard)} voices. These share scenes and measure alike:")
    for one, other in pairs:
        count = _meetings(one, other, together)
        print(f"{one.name} and {other.name}: {_how_alike(one, other)}, {_often(count)}.")


def _often(count: int) -> str:
    return "often together" if count >= _OFTEN else "sometimes together" if count else "never meet"


def _introduce(
    at: int,
    heard: list[_Heard],
    likest: _Heard | None,
    together: Counter[frozenset[str]],
    spoken: dict[str, list],
) -> None:
    now = heard[at]
    count = sum(len(spoken[part.id]) for part in now.parts)
    print(
        f"\n{at + 1} of {len(heard)}: {now.name}, {_WORDS[now.sex]}, "
        f"{now.profile.pitch:.0f} hertz, {count} line(s)."
    )
    if likest is not None:
        how = _how_alike(now, likest) or "but not alike"
        print(f"Closest: {likest.name}, {how}, {_often(_meetings(now, likest, together))}.")


def _join(path: Path, *recordings: Path) -> None:
    """The recordings in a row, with a short gap."""
    pieces: list[np.ndarray] = []
    rate = 0
    for recording in recordings:
        samples, rate = soundfile.read(recording, dtype="float32")
        pieces += [samples, np.zeros(int(_BETWEEN * rate), dtype=np.float32)]
    soundfile.write(path, np.concatenate(pieces[:-1]), rate, subtype="PCM_16")


def _ask(player: tuple[str, ...], recording: Path | None) -> str:
    with _playing(player, recording):
        print("j next, k previous, a again, b back to back with the closest, c change, q finish.")
        while (key := _key()) not in _KEYS:
            if key in "h?":
                print("\n".join(f"{name}: {what}" for name, what in _KEYS.items()))
        return key
