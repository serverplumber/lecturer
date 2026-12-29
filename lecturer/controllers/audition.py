"""Choosing the main voices by ear."""

import json
import os
import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import numpy as np
import soundfile
from cement import Controller

from kinds import KindError
from lecturer.arguments import _OUTPUT_ARGUMENT
from lecturer.controllers.voices import parts_to_play
from lecturer.figures import FiguresError
from lecturer.phases import _company_dir, _fish
from lecturer.workdir import _existing_workdir
from recitation import FishReciter, Lexicon, RunnerError, VoicesError
from recitation.casting import (
    CastingError,
    Part,
    Reader,
    another_sample,
    as_reader,
    fetch_clip,
    readers,
    shortlist,
    usual_accent,
)
from recitation.company import COMPANY, engage, load_company
from recitation.voices import (
    NARRATOR,
    Voice,
    cast_already,
    chosen_by_ear,
    current_reader,
    make_voice,
    recast,
)
from redaction import Utterance
from redaction.dialogue import CastError

_HOME = "auditions"
_PARTS = 8
_CANDIDATES = 5
_LINE = (60, 150)  # letters: about 5 to 12 seconds each
_EARLY = 0.4  # of a part's lines, so that later ones aren't given away
_BETWEEN = 0.8  # seconds between a candidate's two lines
_PLAYERS = (
    ("mpv", "--no-video", "--really-quiet"),
    ("ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"),
    ("pw-play",),
    ("aplay", "-q"),
    ("afplay",),
)
_LANGUAGES = {"fr": "French", "es": "Spanish", "it": "Italian", "de": "German", "la": "Latin"}
_KEYS = {
    "c": "cast this voice in this part",
    "j": "next voice",
    "k": "previous voice",
    "a": "again",
    "d": "delete this voice from this character's list",
    "s": "same voice, different sample",
    "r": "save this voice to your company with a note, without casting it",
    "x": "never offer this voice again, in any book",
    "m": "five more voices",
    "l": "leave this character for later",
    "q": "stop here",
}


class Audition(Controller):
    class Meta:
        label = "audition"
        stacked_on = "base"
        stacked_type = "nested"
        help = "(fiction) choose the main voices by ear"
        description = (
            "Record several readers saying each main character's own lines, then play them "
            "one at a time and keep the one you choose. What you say about a voice is "
            "remembered for every other book. You can stop and carry on later. Without a "
            "terminal to answer from, it only makes the recordings. Costs nothing."
        )
        arguments = [
            _OUTPUT_ARGUMENT,
            (
                ["--character"],
                {
                    "help": f"audition one part, by its name in cast.toml, or {NARRATOR}",
                    "metavar": "NAME",
                },
            ),
            (
                ["--parts"],
                {
                    "help": f"how many of the biggest parts to audition (default {_PARTS})",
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
            self._audition(directory)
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

    def _audition(self, directory: Path) -> None:
        home = _company_dir(self.app)
        everyone, spoken = parts_to_play(directory)
        parts = self._wanted(directory, everyone)
        if not parts:
            self.app.log.info(
                "you have already chosen the main voices; use --character to hear others for "
                "one, or audition-review to compare them all"
            )
            return
        lexicon = Lexicon.load(directory / "lexicon.json")
        lines = {part.id: _to_read(spoken[part.id], lexicon) for part in parts}
        voices: dict[str, Voice] = {}
        studio = _Studio(
            directory / _HOME,
            _fish(self.app, directory, lexicon, notes=False, voices=voices),
            voices,
            lines,
        )
        call = _Call(directory, home, everyone, self.app.pargs.parts)
        offers = {part.id: call.candidates(part) for part in parts}
        if not sys.stdin.isatty():
            for part in parts:
                for reader in offers[part.id]:
                    studio.record(part.id, reader)
                self.app.log.info(f"{part.id}: {len(offers[part.id])} voice(s) recorded")
            self.app.log.info("run this in a terminal to choose")
            return
        player = _player()
        studio.record_behind([(part.id, reader) for part in parts for reader in offers[part.id]])
        try:
            for number, part in enumerate(parts, 1):
                print(f"\nPart {number} of {len(parts)}: {part.id}, {len(spoken[part.id])} lines.")
                if about := part.description.removeprefix("unknown").strip("; "):
                    print(about)
                booth = _Booth(
                    call,
                    studio,
                    player,
                    part,
                    offers[part.id],
                    len(spoken[part.id]),
                    _foreign(lines[part.id], lexicon),
                )
                if not booth.choose():
                    print("Stopped. Run this again to carry on where you left off.")
                    return
            print("\nThat was the last one. To compare all the voices, run audition-review.")
        finally:
            studio.stop()

    def _wanted(self, directory: Path, everyone: list[Part]) -> list[Part]:
        """The part asked for, or the biggest ones nobody has chosen a voice for."""
        if name := self.app.pargs.character:
            if found := [part for part in everyone if part.id == name]:
                return found
            raise CastingError(f"nobody called {name} speaks; names are as in cast.toml")
        settled = chosen_by_ear(directory)
        catalogue = {reader.id: reader for reader in readers()}
        chosen, _ids = cast_already(directory)
        return [
            part
            for part in everyone[: self.app.pargs.parts]
            if part.id not in chosen
            # A voice with no reader in the catalogue was put there by hand.
            or (
                part.id not in settled and current_reader(directory, part.id, catalogue) is not None
            )
        ]


class _Call:
    """Who is asked to audition for what; kept, so that stopping loses nothing.

    A list is only good for the description it was made from: once a part's
    accent, age or voice changes in the cast, it is asked for afresh.
    """

    def __init__(self, directory: Path, home: Path, parts: list[Part], main: int) -> None:
        self.directory, self.home = directory, home
        self._main = [part.id for part in parts[:main]]
        self._usual = usual_accent(parts)
        self._path = directory / _HOME / "candidates.json"
        self._wanted = {part.id: self._description(part) for part in parts}
        saved = json.loads(self._path.read_text()) if self._path.exists() else {}
        self._saved: dict[str, list[Reader]] = {
            name: [as_reader(entry) for entry in kept["readers"]]
            for name, kept in saved.items()
            # A bare list is from before descriptions were kept with them.
            if isinstance(kept, dict) and kept["wanted"] == self._wanted.get(name)
        }
        self._deleted: dict[str, set[str]] = {
            name: set(saved[name].get("deleted", [])) for name in self._saved
        }

    def _description(self, part: Part) -> str:
        """Everything in the cast that decides who is asked."""
        languages = ", ".join(f"{code}: {how}" for code, how in sorted(part.languages.items()))
        return " | ".join([part.gender, part.description, languages, *self._usual])

    def _busy(self) -> set[str]:
        """Readers with a main part already."""
        return cast_already(self.directory, self._main)[1]

    def candidates(self, part: Part) -> list[Reader]:
        company = load_company(self.home)
        taken = self._busy()
        now = current_reader(
            self.directory, part.id, {reader.id: reader for reader in readers()} | company
        )
        listed = [
            company.get(reader.id, reader) if not reader.local else reader
            for reader in self._saved.get(part.id, [])
            if (reader.id not in taken or (now and reader.id == now.id))
            and reader.id not in self._deleted.get(part.id, ())
            and not (reader.id in company and company[reader.id].avoid)
        ]
        if now and now.id in self._deleted.get(part.id, ()):
            now = None
        if not listed:
            listed = ([now] if now else []) + self.more(part, _CANDIDATES - bool(now))
        self._save(part.id, listed)
        return list(listed)

    def delete(self, part: Part, reader: Reader) -> None:
        """Not for this part, though any other may still have them."""
        self._deleted.setdefault(part.id, set()).add(reader.id)
        self._save(part.id, [kept for kept in self._saved[part.id] if kept.id != reader.id])

    def more(self, part: Part, count: int = _CANDIDATES) -> list[Reader]:
        """Others who could play it, offered to nobody else meanwhile."""
        offered = {reader.id for listed in self._saved.values() for reader in listed}
        offered |= self._deleted.get(part.id, set())
        found = shortlist(part, self._busy() | offered, self._usual, load_company(self.home), [])
        # Those with nothing to do in this book first; a small part gives way otherwise.
        _names, taken = cast_already(self.directory)
        found.sort(key=lambda reader: reader.id in taken)
        self._save(part.id, self._saved.get(part.id, []) + found[:count])
        return found[:count]

    def _save(self, name: str, listed: list[Reader]) -> None:
        self._saved[name] = listed
        self._path.parent.mkdir(exist_ok=True)
        self._path.write_text(
            json.dumps(
                {
                    part: {
                        "wanted": self._wanted[part],
                        "readers": [asdict(reader) for reader in found],
                        "deleted": sorted(self._deleted.get(part, ())),
                    }
                    for part, found in self._saved.items()
                },
                ensure_ascii=False,
                indent=1,
            )
        )


class _Studio:
    """Records candidates, in the background when somebody is already listening.

    One line at a time, since there is one model. What is recorded already never
    waits for it, and whoever the listener is waiting for goes ahead of the queue.
    """

    def __init__(
        self,
        home: Path,
        fish: FishReciter,
        voices: dict[str, Voice],
        lines: dict[str, list[Utterance]],
    ) -> None:
        self._home, self._fish, self._voices, self._lines = home, fish, voices, lines
        self._model = threading.Lock()
        self._free = threading.Event()  # cleared while the listener is waiting
        self._free.set()
        self._stopped = False
        self._work = threading.Condition()
        self._queue: list[tuple[str, Reader]] = []

    def clip(self, reader: Reader) -> Path:
        """What the reader is imitated from, fetched if it isn't here yet."""
        name = re.sub(r"\W+", "_", f"{reader.id}_{reader.sample}")
        path = self._home / "clips" / f"{name}.wav"
        if reader.local:
            return Path(reader.local)
        if not path.exists():
            half = path.with_suffix(f".{threading.get_ident()}.part.wav")
            fetch_clip(reader, half)
            half.rename(path)
        return path

    def has(self, part: str, reader: Reader) -> bool:
        return self._path(part, self._voice(part, reader), reader).exists()

    def _voice(self, part: str, reader: Reader) -> Voice:
        return make_voice(part, self.clip(reader), reader.words, sorted(reader.native))

    def _path(self, part: str, voice: Voice, reader: Reader) -> Path:
        return self._home / part / f"{reader.id}-{voice.digest[:12]}.wav"

    def record(self, part: str, reader: Reader, *, behind: bool = False) -> Path:
        voice = self._voice(part, reader)
        path = self._path(part, voice, reader)
        return path if path.exists() else self._make(part, voice, path, behind=behind)

    def _make(self, part: str, voice: Voice, path: Path, *, behind: bool = False) -> Path:
        gap = np.zeros(int(_BETWEEN * self._fish.sample_rate), dtype=np.float32)
        pieces: list[np.ndarray] = []
        for line in self._lines[part]:
            if behind:
                self._free.wait()
            said = self._say(voice, line)
            if said is not None:
                pieces += [gap, said] if pieces else [said]
        if not pieces:
            raise CastingError(f"{part} says nothing that can be read aloud")
        path.parent.mkdir(parents=True, exist_ok=True)
        half = path.with_suffix(f".{threading.get_ident()}.part.wav")
        soundfile.write(half, np.concatenate(pieces), self._fish.sample_rate, subtype="PCM_16")
        half.rename(path)
        return path

    def record_cast(self, part: str, voice: Voice) -> Path:
        """The voice a part has now, whichever audition or clip it came from."""
        kept = self._kept(part, voice)
        return kept or self._make(part, voice, self._home / part / f"cast-{voice.digest[:12]}.wav")

    def has_cast(self, part: str, voice: Voice) -> bool:
        return self._kept(part, voice) is not None

    def _kept(self, part: str, voice: Voice) -> Path | None:
        return next(iter(sorted((self._home / part).glob(f"*-{voice.digest[:12]}.wav"))), None)

    def _say(self, voice: Voice, line: Utterance) -> np.ndarray | None:
        # Named for the recording, so that one candidate's usual level isn't
        # worked out from another's.
        name = voice.digest
        with self._model:
            self._voices[name] = replace(voice, name=name)
            self._fish.begin()
            return self._fish.utter(replace(line, speaker=name, direction=None))

    def record_now(self, part: str, reader: Reader) -> Path:
        self._free.clear()
        try:
            return self.record(part, reader)
        finally:
            self._free.set()

    def record_behind(self, wanted: list[tuple[str, Reader]]) -> None:
        self._queue = list(wanted)
        threading.Thread(target=self._work_through, daemon=True).start()

    def _work_through(self) -> None:
        while True:
            with self._work:
                self._work.wait_for(lambda: self._queue or self._stopped)
                if self._stopped:
                    return
                part, reader = self._queue.pop(0)
            try:
                self.record(part, reader, behind=True)
            except (CastingError, RunnerError, OSError):
                continue  # said when the listener gets there and it is tried again

    def expect(self, part: str, readers: list[Reader]) -> None:
        """What the listener is likely to ask for next; nothing else for this part."""
        with self._work:
            others = [(name, reader) for name, reader in self._queue if name != part]
            self._queue = [(part, reader) for reader in readers] + others
            self._work.notify()

    def stop(self) -> None:
        with self._work:
            self._stopped = True
            self._work.notify()


@dataclass
class _Booth:
    """One part, and the listener choosing who plays it."""

    call: _Call
    studio: _Studio
    player: tuple[str, ...]
    part: Part
    offers: list[Reader]
    count: int
    foreign: list[str]  # languages with a word or more in the lines they read

    def choose(self) -> bool:
        """Whether to go on to the next part."""
        tried = {reader.sample for reader in self.offers}
        at, play = 0, True
        while self.offers:
            reader = self.offers[at]
            if play:
                print(f"\nVoice {at + 1} of {len(self.offers)}, reader {reader.id}.")
                if reader.heard:
                    print(f"You said: {reader.heard}")
            self.studio.expect(self.part.id, self.offers[at + 1 :] + self.offers[:at])
            recording = self._recording(reader) if play else None
            key = self._ask(recording)
            play = True
            if key == "c":
                self._keep(reader)
                self.studio.expect(self.part.id, [])
                return True
            if key == "l":
                return True
            if key == "q":
                return False
            if key == "j":
                at += 1
                if at == len(self.offers):
                    print("Those are all of them. Back to the first; press m for more.")
                    at = 0
            elif key == "k":
                if at == 0:
                    print("That was the first. On to the last.")
                at = (at or len(self.offers)) - 1
            elif key == "d":
                self.call.delete(self.part, reader)
                del self.offers[at]
                print(f"Deleted reader {reader.id} from this character's list.")
                if not self.offers:
                    print("That was the last of them. Looking for more.")
                    self.offers += self._more()
                at = at if at < len(self.offers) else 0
            elif key == "s":
                print("Looking for another sample.")
                other = self._try_another(reader, tried)
                if other is None:
                    print("There is no other sample of this voice.")
                    play = False
                else:
                    tried.add(other.sample)
                    self.offers[at] = other
            elif key == "r":
                self.offers[at] = self._remark(reader)
                print(f"Saved to your company, not cast. Notes are in {self.call.home / COMPANY}")
                play = False
            elif key == "x":
                engage(
                    self.call.home, reader, self.studio.clip(reader), "", reader.native, avoid=True
                )
                print("You won't be offered this voice again.")
                del self.offers[at]
                at = min(at, len(self.offers) - 1)
            elif key == "m":
                if found := self._more():
                    at = len(self.offers)
                    self.offers += found
                else:
                    print("There is nobody else.")
                    play = False
        print("There is nobody left to hear for this part.")
        return True

    def _more(self) -> list[Reader]:
        try:
            return self.call.more(self.part)
        except CastingError:  # nobody is left
            return []

    def _recording(self, reader: Reader) -> Path | None:
        try:
            if not self.studio.has(self.part.id, reader):
                print("Recording; one moment.")
            return self.studio.record_now(self.part.id, reader)
        except (CastingError, RunnerError) as error:
            print(f"This voice couldn't be recorded: {error}")
            return None

    def _try_another(self, reader: Reader, tried: set[str]) -> Reader | None:
        try:
            return another_sample(reader, tried)
        except CastingError as error:
            print(error)
            return None

    def _ask(self, recording: Path | None) -> str:
        """One key, which also cuts the playing short."""
        with _playing(self.player, recording):
            print(
                "c cast, j next, k previous, a again, d delete, s another sample, h all the keys."
            )
            while (key := _key()) not in _KEYS:
                if key in "h?":
                    print("\n".join(f"{name}: {what}" for name, what in _KEYS.items()))
            return key

    def _keep(self, reader: Reader) -> None:
        reader = self._remark(reader)
        clip = self.studio.clip(reader)
        recast(self.call.directory, self.part.id, reader, clip, self.count)
        print(f"Cast: reader {reader.id} plays {self.part.id}.")

    def _remark(self, reader: Reader) -> Reader:
        heard = input("What do you hear, in a few words? Enter for nothing: ").strip()
        speaks = reader.native
        for code in self.foreign:  # only what was just heard can be judged
            name = _LANGUAGES.get(code, code)
            answer = input(f"Did the {name} sound native? y, n, or Enter if you can't say: ")
            if answer.strip().lower().startswith("y"):
                speaks.add(code)
            elif answer.strip().lower().startswith("n"):
                speaks.discard(code)
        engage(self.call.home, reader, self.studio.clip(reader), heard, speaks)
        known = load_company(self.call.home)[reader.id]
        if known.accent != reader.accent:
            print(f"Noted as {known.accent}, not {reader.accent}.")
        # Still pointing at this sample, not the copy, so another can be asked for.
        return replace(reader, heard=known.heard, accent=known.accent, speaks=known.speaks)


@contextmanager
def _playing(player: tuple[str, ...], recording: Path | None) -> Iterator[None]:
    """Play while the listener makes up their mind, and stop when they have."""
    if recording is None:
        yield
        return
    quiet = subprocess.DEVNULL
    sound = subprocess.Popen([*player, str(recording)], stdin=quiet, stdout=quiet, stderr=quiet)
    try:
        yield
    finally:
        sound.terminate()
        sound.wait()


def _player() -> tuple[str, ...]:
    player = next((command for command in _PLAYERS if shutil.which(command[0])), None)
    if player is None:
        names = ", ".join(command[0] for command in _PLAYERS)
        raise CastingError(f"nothing here can play sound: install one of {names}")
    return player


def _key() -> str:
    import termios  # not on Windows, where the rest of Lecturer still works
    import tty

    sys.stdout.flush()
    terminal = sys.stdin.fileno()
    before = termios.tcgetattr(terminal)
    try:
        tty.setcbreak(terminal)
        typed = os.read(terminal, 16).decode(errors="ignore").lower()
    finally:
        termios.tcsetattr(terminal, termios.TCSADRAIN, before)
    if typed.startswith("\x1b"):  # an arrow, which arrives as several characters
        return " "
    return typed[:1] or "q"


def _foreign(lines: list[Utterance], lexicon: Lexicon | None) -> list[str]:
    entries = [entry for line in lines if lexicon for _text, entry in lexicon.pointed(line.text)]
    return sorted(
        ({line.lang for line in lines} | {e["from"] for e in entries if e and "from" in e}) - {"en"}
    )


def _to_read(said: list[Utterance], lexicon: Lexicon | None) -> list[Utterance]:
    """Two of a part's own lines: one with a hard word in it, if there is one."""
    early = said[: max(2, int(len(said) * _EARLY))]
    fair = [line for line in early if _LINE[0] <= len(line.text) <= _LINE[1]]
    fair = fair or sorted(early, key=lambda line: abs(len(line.text) - _LINE[0]))[:2]
    hard = [
        line
        for line in fair
        if lexicon and any(entry for _text, entry in lexicon.pointed(line.text))
    ]
    longest = sorted(fair, key=lambda line: len(line.text), reverse=True)
    first = hard[:1] or longest[:1]
    return first + [line for line in longest if line not in first][:1]
