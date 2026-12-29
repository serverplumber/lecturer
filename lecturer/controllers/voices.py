from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cement import Controller

from kinds import KindError, load_type
from kinds.fiction import GLOSSED, Fiction
from lecturer.arguments import _OUTPUT_ARGUMENT
from lecturer.figures import FiguresError, speak_pictures
from lecturer.io import read_redactions
from lecturer.phases import _company_dir
from lecturer.workdir import _existing_workdir
from recitation import VoicesError
from recitation.casting import CastingError, Part, Reader, choose, fetch_clip
from recitation.company import load_company
from recitation.voices import NARRATOR, VOICES, add_voices, cast_already
from redaction import Utterance
from redaction.dialogue import CAST_DIR, CAST_FILE, Cast, CastError, load_cast
from redaction.dialogue.cast import DESCRIBER, UNKNOWN


class DraftVoices(Controller):
    class Meta:
        label = "draft-voices"
        stacked_on = "base"
        stacked_type = "nested"
        help = "(fiction) find a recorded voice for every character, then stop for review"
        description = (
            "Match each character's description in cast.toml with a reader from an open "
            "collection of audiobook volunteers, download a few seconds of each, and list "
            f"them in {VOICES} for recite --engine fish. Costs nothing. Voices already "
            "there are never changed: delete one to have it cast again."
        )
        arguments = [_OUTPUT_ARGUMENT]

    def _default(self):
        directory = _existing_workdir(self.app)
        if directory is None:
            return
        try:
            self._draft(directory)
        except (CastError, CastingError, FiguresError, KindError, VoicesError) as error:
            self.app.log.error(str(error))
            self.app.exit_code = 1

    def _draft(self, directory: Path) -> None:
        everyone, lines = parts_to_play(directory)
        taken, readers = cast_already(directory)
        parts = [part for part in everyone if part.id not in taken]
        if not parts:
            self.app.log.info("everyone who speaks already has a voice")
            return
        chosen = choose(parts, readers, load_company(_company_dir(self.app)))
        self.app.log.info(f"fetching {len(chosen)} voice(s)")

        def fetch(entry: tuple[str, Reader]) -> CastingError | None:
            name, reader = entry
            try:
                fetch_clip(reader, directory / "voices" / f"{name}.wav")
            except CastingError as error:
                return error
            return None

        with ThreadPoolExecutor(4) as pool:
            errors = list(pool.map(fetch, chosen.items()))
        fetched = {
            name: reader
            for (name, reader), error in zip(chosen.items(), errors, strict=True)
            if error is None
        }
        add_voices(directory, fetched, {name: len(said) for name, said in lines.items()})
        self.app.log.info(
            f"{len(fetched)} voice(s) added to {directory / VOICES}: play the clips in "
            f"{directory / 'voices'}, or run audition to choose the main ones by ear"
        )
        if failed := [error for error in errors if error is not None]:
            raise CastingError(f"{len(failed)} not fetched, run this again for them: {failed[0]}")


def parts_to_play(directory: Path) -> tuple[list[Part], dict[str, list[Utterance]]]:
    """The narrator and everyone who speaks, and the lines each of them has.

    Whoever describes the pictures comes last, if any are described.
    """
    kind = load_type(directory)
    if not isinstance(kind, Fiction):
        raise KindError(f"only fiction has a cast, and {directory} holds a {kind.name}")
    if (directory / CAST_DIR).is_dir():
        raise KindError(
            f"{directory} is a collection, and its stories would have to share one "
            f"{VOICES}; write that by hand for now"
        )
    cast = load_cast(directory, "")
    if cast is None:
        raise KindError(f"no {CAST_FILE} yet: run `lecturer draft-cast` first")
    script = read_redactions(directory, GLOSSED.name)
    if script is None:
        raise KindError("nobody knows who speaks yet: run `lecturer redact --llm` first")
    lines: dict[str, list[Utterance]] = {NARRATOR: []}
    for section in speak_pictures(script, directory).sections:
        if kind.skip(section.title):
            continue
        for line in section.utterances:
            if line.clip is not None:
                continue
            if line.speaker in (None, UNKNOWN, cast.narrator):
                lines[NARRATOR].append(line)
            else:
                lines.setdefault(line.speaker, []).append(line)
    speakers = Counter(
        {n: len(said) for n, said in lines.items() if n not in (NARRATOR, DESCRIBER)}
    )
    parts = _parts(cast, speakers)
    if DESCRIBER in lines:
        parts.append(_describer(parts[0]))
    return parts, lines


def _describer(narrator: Part) -> Part:
    """Somebody who won't be taken for the narrator."""
    other = {"male": "female", "female": "male"}.get(narrator.gender.lower(), "")
    return Part(DESCRIBER, other, "calm", {})


def _parts(cast: Cast, lines: Counter[str]) -> list[Part]:
    """The narrator, then everyone who speaks, the biggest parts first."""
    parts = [_part(cast, cast.narrator, NARRATOR)]
    return parts + [_part(cast, name, name) for name, _ in lines.most_common()]


def _part(cast: Cast, character: str | None, name: str) -> Part:
    details = cast.characters[character].details if character in cast.characters else {}
    languages = details.get("languages")
    return Part(
        id=name,
        gender=str(details.get("gender", "")),
        description=f"{details.get('age', '')}; {details.get('voice', '')}",
        languages={str(k): str(v) for k, v in languages.items()}
        if isinstance(languages, dict)
        else {},
    )
