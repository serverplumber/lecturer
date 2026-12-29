"""Who is in a story, and how each of them sounds.

One model call reads the whole text and drafts ``cast.toml``: a synopsis,
the characters, and whether one voice or several would suit the book. After
that the file is the user's, and is never drafted again. A collection has one
file per story, in ``cast/``, since its stories share no characters.
"""

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import tomlkit
from pydantic import BaseModel

from redaction.base import Manner, Script

NARRATOR = "narrator"
UNKNOWN = "unknown"
DESCRIBER = "describer"  # whoever says what the pictures show
CAST_FILE = "cast.toml"
CAST_DIR = "cast"

_ID = re.compile(r"[a-z][a-z0-9_]*")
_HEADINGS = {"section", "reading", "narrator", "synopsis"}
_RESERVED = _HEADINGS | {NARRATOR, UNKNOWN, DESCRIBER}

SURVEY_SYSTEM = """\
You are preparing a work of fiction to be performed as an audiobook. You are given \
the whole text. Your notes will be used by assistants who see one scene at a time: \
one works out who speaks each line and how it should be delivered, another casts \
the voices. Return:

- synopsis: about 300 words. The story and its arc, how the prose works, and what \
the people are not saying aloud. Say what the ending changes, since the assistants \
will not see it coming. No praise.
- reading: "solo" if one voice should read everything, which suits a story told by \
its main character; otherwise "cast". reason: one short sentence.
- narrator: the id of the character telling the story in the first person, or null \
if the narrator is not one of the characters.
- characters: everyone who speaks at least one line, and nobody else.

For each character:
- id: a short lower-case name of letters, digits and underscores, such as "girl" or \
"brett_ashley".
- name: the name or the phrase the text uses most.
- aliases: every other name or description the text uses for them.
- gender and age: as the text gives or plainly implies them, else "unknown".
- languages: each language they speak aloud in the story, with its ISO code and how \
they speak it: "native, American", "fluent, American accent". Give an accent only \
where the text states or plainly implies it. Never infer one from a name.
- person: who they are and what they want, in one or two sentences.
- voice: how that should sound, in one sentence a voice actor could use.
- note: empty, unless two characters may be the same person, in disguise or with the \
fact withheld. Then keep them as two characters and say here whom you suspect, since \
one voice for both would give it away.\
"""


class Tongue(BaseModel):
    code: str
    manner: str


class SurveyedCharacter(BaseModel):
    id: str
    name: str
    aliases: list[str]
    gender: str
    age: str
    languages: list[Tongue]
    person: str
    voice: str
    note: str


class Survey(BaseModel):
    synopsis: str
    reading: Literal["solo", "cast"]
    reason: str
    narrator: str | None
    characters: list[SurveyedCharacter]


class CastError(ValueError):
    """A cast file, most likely hand-edited, that can't be read."""


@dataclass
class Character:
    id: str
    name: str
    aliases: list[str] = field(default_factory=list)
    details: dict[str, object] = field(default_factory=dict)


@dataclass
class Cast:
    synopsis: str
    narrator: str | None
    characters: dict[str, Character]

    def resolve(self, name: str) -> str | None:
        """The id meant by ``name``: an id, or a character's name or alias.

        Labels already paid for outlive a character being renamed, as long as
        the old id is kept as an alias.
        """
        if name in self.characters:
            return name
        wanted = name.casefold().replace("_", " ")
        found = [
            character.id
            for character in self.characters.values()
            if wanted in (known.casefold() for known in (character.name, *character.aliases))
        ]
        return found[0] if len(found) == 1 else None

    def described(self) -> str:
        """The cast as the model is shown it."""
        lines = [f"Synopsis:\n{self.synopsis}\n", "Characters, by id:"]
        for character in self.characters.values():
            known = f" (also: {', '.join(character.aliases)})" if character.aliases else ""
            details = "; ".join(
                f"{key}: {_said(value)}" for key, value in character.details.items()
            )
            lines.append(f"- {character.id}: {character.name}{known}. {details}")
        if self.narrator:
            lines.append(f"\nThe narrator is {self.narrator}, telling the story in person.")
        return "\n".join(lines)


def _said(value: object) -> str:
    if isinstance(value, dict):
        return ", ".join(f"{key} ({entry})" for key, entry in value.items())
    return str(value)


def story_text(script: Script) -> str:
    """What the survey reads: the author's words, without the pictures."""
    return "\n\n".join(
        f"# {section.title}\n\n"
        + "\n\n".join(u.text for u in section.utterances if u.manner is not Manner.DESCRIPTION)
        for section in script.sections
    )


def load_cast(directory: Path, title: str) -> Cast | None:
    """The cast for the section called ``title``: its own, or the whole book's."""
    for path in sorted((directory / CAST_DIR).glob("*.toml")):
        if cast_section(path) == title:
            return _parse(path, _read(path))
    path = directory / CAST_FILE
    return _parse(path, _read(path)) if path.exists() else None


def cast_section(path: Path) -> str | None:
    """The title of the story a file in ``cast/`` is for."""
    return _read(path).get("section")


def _read(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as error:
        raise CastError(f"{path}: {error}") from error


def _parse(path: Path, data: dict) -> Cast:
    characters = {}
    for key, value in data.items():
        if key in _HEADINGS:
            continue
        if not isinstance(value, dict):
            raise CastError(f"{path}: {key} is neither a character nor a setting")
        if not _ID.fullmatch(key) or key in _RESERVED:
            raise CastError(
                f"{path}: [{key}] can't name a character; use lower-case letters, "
                "digits and underscores"
            )
        details = dict(value)
        name = str(details.pop("name", key))
        aliases = details.pop("aliases", [])
        if not isinstance(aliases, list):
            raise CastError(f"{path}: the aliases of [{key}] must be a list")
        characters[key] = Character(key, name, [str(alias) for alias in aliases], details)
    narrator = data.get("narrator")
    if narrator is not None and narrator not in characters:
        raise CastError(f"{path}: the narrator, {narrator}, is not one of the characters")
    return Cast(str(data.get("synopsis", "")).strip(), narrator, characters)


def write_cast(survey: Survey, path: Path, section: str | None = None) -> None:
    """Write a survey as a file to be edited by hand."""
    ids = _ids(survey)
    named = [character.id for character in survey.characters]
    document = tomlkit.document()
    document.add(tomlkit.comment("Who is in this story, and how each of them sounds."))
    document.add(tomlkit.comment("Drafted once by a model. Edit it freely; it is never redrafted."))
    if section is not None:
        document["section"] = section
    document["reading"] = survey.reading
    document["reading"].comment(" ".join(survey.reason.split()))
    if survey.narrator in named:
        document["narrator"] = ids[named.index(survey.narrator)]
    document["synopsis"] = tomlkit.string(f"{survey.synopsis.strip()}\n", multiline=True)
    for key, character in zip(ids, survey.characters, strict=True):
        table = tomlkit.table()
        table["name"] = character.name
        if character.aliases:
            table["aliases"] = character.aliases
        table["gender"] = character.gender
        table["age"] = character.age
        languages = tomlkit.inline_table()
        for tongue in character.languages:
            languages[tongue.code] = tongue.manner
        table["languages"] = languages
        table["person"] = character.person
        table["voice"] = character.voice
        if character.note.strip():
            table["note"] = character.note
        document[key] = table
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(tomlkit.dumps(document))


def _ids(survey: Survey) -> list[str]:
    """Each character's id, in order, made safe for a tag and unique."""
    ids: list[str] = []
    for character in survey.characters:
        slug = re.sub(r"[^a-z0-9]+", "_", character.id.lower()).strip("_")
        if not _ID.fullmatch(slug) or slug in _RESERVED:
            slug = f"the_{slug}".rstrip("_")
        base, number = slug, 2
        while slug in ids:
            slug, number = f"{base}_{number}", number + 1
        ids.append(slug)
    return ids
