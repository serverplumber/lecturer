from pathlib import Path

from cement import Controller

from extraction import Extraction
from kinds import KindError, load_type
from kinds.fiction import Fiction, as_printed
from lecturer.arguments import (
    _OUTPUT_ARGUMENT,
    _PROVIDER_ARGUMENTS,
    _SECTIONS_ARGUMENT,
    _SPENDING_ARGUMENTS,
)
from lecturer.phases import _extract_phase, _provider, _section_skip
from lecturer.spend import confirm_most
from lecturer.workdir import _existing_workdir, section_stem
from redaction import DEFAULT_MODELS, Provider, ProviderError, Script, price_tokens
from redaction.dialogue import (
    CAST_DIR,
    CAST_FILE,
    SURVEY_SYSTEM,
    CastError,
    Survey,
    cast_section,
    story_text,
    write_cast,
)
from redaction.providers import AnthropicProvider
from redaction.usage import append_usage, new_record


class DraftCast(Controller):
    class Meta:
        label = "draft-cast"
        stacked_on = "base"
        stacked_type = "nested"
        help = "(fiction) draft cast.toml, the characters and how they sound, then stop for review"
        description = (
            "Read the whole story with a model, once, and write down who is in it and "
            "how each of them sounds, then stop: look it over before redact --llm, "
            "which works from it. An existing cast is never overwritten; delete the "
            "file to have it drafted again."
        )
        arguments = [
            _OUTPUT_ARGUMENT,
            (
                ["--stories"],
                {
                    "help": "the book is a collection: draft a cast for each story, in "
                    f"{CAST_DIR}/ (--sections picks which)",
                    "action": "store_true",
                    "dest": "stories",
                },
            ),
            _SECTIONS_ARGUMENT,
            *_SPENDING_ARGUMENTS,
            *_PROVIDER_ARGUMENTS,
        ]

    def _default(self):
        directory = _existing_workdir(self.app)
        if directory is None:
            return
        try:
            self._draft(directory)
        except (CastError, KindError, ProviderError) as error:
            self.app.log.error(str(error))
            self.app.exit_code = 1

    def _draft(self, directory: Path) -> None:
        kind = load_type(directory)
        if not isinstance(kind, Fiction):
            raise KindError(f"only fiction has a cast, and {directory} holds a {kind.name}")
        args = self.app.pargs
        if args.sections and not args.stories:
            raise KindError(
                "a novel's cast is drafted from all of it; add --stories if each "
                "section is a story of its own"
            )
        extraction = _extract_phase(self.app, directory, None)
        if extraction is None:
            return
        wanted = self._wanted(extraction, directory, kind)
        if not wanted:
            self.app.log.info("every cast asked for is already drafted; delete one to redo it")
            return
        provider = _provider(self.app, DEFAULT_MODELS)
        if not self._confirm(provider, [text for _, _, text in wanted]):
            self.app.exit_code = 1
            return
        for path, title, text in wanted:
            survey = self._survey(provider, directory, text)
            if survey is None:
                self.app.log.error(f"no usable answer for {title or 'the book'}; nothing written")
                self.app.exit_code = 1
                continue
            write_cast(survey, path, section=title)
            self.app.log.info(
                f"{len(survey.characters)} character(s) drafted into {path}: look them over, "
                "then run redact --llm"
            )

    def _wanted(
        self, extraction: Extraction, directory: Path, kind: Fiction
    ) -> list[tuple[Path, str | None, str]]:
        """Each cast to draft: where it goes, the story it is for, the text to read."""
        skip = _section_skip(kind, self.app.pargs.sections)
        sections = as_printed(extraction).sections
        if not self.app.pargs.stories:
            path = directory / CAST_FILE
            if path.exists():
                return []
            return [(path, None, story_text(Script([s for s in sections if not skip(s.title)])))]
        wanted = []
        matched = False
        for index, section in enumerate(sections, start=1):
            if skip(section.title) or not section.utterances:
                continue
            matched = True
            if not (path := _story_path(directory, index, section.title)).exists():
                wanted.append((path, section.title, story_text(Script([section]))))
        if not matched:
            raise KindError("no section matches")
        return wanted

    def _confirm(self, provider: Provider, texts: list[str]) -> bool:
        tokens = None
        if isinstance(provider, AnthropicProvider):
            tokens = sum(provider.count_input_tokens(SURVEY_SYSTEM, t, Survey) for t in texts)
        return confirm_most(
            self.app, provider, "read the text and draft the cast", Survey.__name__, texts, tokens
        )

    def _survey(self, provider: Provider, directory: Path, text: str) -> Survey | None:
        names = (
            "input_tokens",
            "output_tokens",
            "truncated",
            "cache_creation_input_tokens",
            "cache_read_input_tokens",
        )
        before = {name: getattr(provider, name, 0) for name in names}
        survey = provider.ask(SURVEY_SYSTEM, text, Survey)
        spent = {name: getattr(provider, name, 0) - before[name] for name in names}
        append_usage(
            directory / "cast_usage.jsonl",
            new_record(provider_label=provider.label, calls=1, **spent),
        )
        dollars = price_tokens(
            provider.label.partition("/")[2],
            input_tokens=spent["input_tokens"],
            output_tokens=spent["output_tokens"],
        )
        cost = f"${dollars:.2f}" if dollars is not None else "no pricing on file"
        self.app.log.info(
            f"billed {spent['input_tokens']} input + {spent['output_tokens']} output tokens "
            f"on {provider.label} (real cost: {cost})"
        )
        return survey


def _story_path(directory: Path, index: int, title: str) -> Path:
    """Where a story's cast is, or would go: the file may have been renamed since."""
    for path in sorted((directory / CAST_DIR).glob("*.toml")):
        if cast_section(path) == title:
            return path
    return directory / CAST_DIR / f"{section_stem(index, title)}.toml"
