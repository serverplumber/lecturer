from pathlib import Path

from cement import Controller

from extraction import Extraction, Figure, Section
from kinds import KindError, load_type
from kinds.fiction import Fiction
from lecturer.arguments import (
    _OUTPUT_ARGUMENT,
    _PROVIDER_ARGUMENTS,
    _SECTIONS_ARGUMENT,
    _SPENDING_ARGUMENTS,
)
from lecturer.figures import (
    FIGURES,
    INDEX,
    NOTHING_TO_SAY,
    FiguresError,
    contexts_of,
    enter_answer,
)
from lecturer.phases import _extract_phase, _provider, _section_skip
from lecturer.spend import ask_and_record, confirm_most
from lecturer.workdir import _existing_workdir
from redaction import DEFAULT_MODELS, Provider, ProviderError
from redaction.pictures import (
    BATCH,
    PICTURES_SYSTEM,
    PictureScripts,
    Question,
    as_shown,
    ask_for,
)
from redaction.providers import AnthropicProvider

_PASSAGES = 3
_REACH = 1200  # characters either side: a diagram's explanation is often a page long


class DraftFigures(Controller):
    class Meta:
        label = "draft-figures"
        stacked_on = "base"
        stacked_type = "nested"
        help = "(fiction) have a model say what the pictures show, then stop for review"
        description = (
            "Show a model each picture that has nothing to say in its place yet, with the "
            f"text around it, and enter what it writes in {FIGURES}/{INDEX}, then stop: "
            "have someone who can see look it over. Printed words are copied out, drawings "
            "and diagrams described, ornaments marked. A picture with a script, a recording "
            "or a description in the ebook is never sent."
        )
        arguments = [
            _OUTPUT_ARGUMENT,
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
        except (FiguresError, KindError, ProviderError) as error:
            self.app.log.error(str(error))
            self.app.exit_code = 1

    def _draft(self, directory: Path) -> None:
        kind = load_type(directory)
        if not isinstance(kind, Fiction):
            raise KindError(f"nothing speaks the pictures of a {kind.name} yet")
        extraction = _extract_phase(self.app, directory, None)
        if extraction is None:
            return
        spoken = [section for section in extraction.sections if not kind.skip(section.title)]
        skip = _section_skip(kind, self.app.pargs.sections)
        asked = Extraction([section for section in spoken if not skip(section.title)])
        waiting = [figure for figure in asked.figures if figure.open_question == NOTHING_TO_SAY]
        if not waiting:
            self.app.log.info("every picture asked for already has something said in its place")
            return
        questions = self._questions(waiting, spoken)
        if not questions:
            self.app.exit_code = 1
            return
        batches = [questions[at : at + BATCH] for at in range(0, len(questions), BATCH)]
        provider = _provider(self.app, DEFAULT_MODELS)
        if not self._confirm(provider, batches, len(questions)):
            self.app.exit_code = 1
            return
        inline = {
            figure.ref
            for figure in waiting
            for section in spoken
            for paragraph in section.text.split("\n\n")
            if figure.marker in paragraph and paragraph.strip() != figure.marker
        }
        entered = doubtful = 0
        for batch in batches:
            answer = ask_and_record(
                self.app,
                provider,
                directory / "figures_usage.jsonl",
                PICTURES_SYSTEM,
                ask_for(batch),
                PictureScripts,
                images=[question.picture for question in batch],
            )
            sent = {question.picture.name for question in batch}
            for picture in answer.pictures if answer else []:
                if picture.ref in sent and enter_answer(
                    directory, picture, provider.model_id, alone=picture.ref not in inline
                ):
                    entered += 1
                    doubtful += bool(picture.doubt.strip())
        self.app.log.info(
            f"{entered} picture(s) drafted into {directory / FIGURES / INDEX}, {doubtful} of "
            "them with a doubt: have someone who can see check them, then recite"
        )
        if missed := len(questions) - entered:
            self.app.log.warning(f"{missed} picture(s) got no usable answer: run this again")
            self.app.exit_code = 1

    def _questions(self, waiting: list[Figure], spoken: list[Section]) -> list[Question]:
        questions = []
        for figure in waiting:
            picture = as_shown(figure.ref, figure.image, figure.suffix)
            if picture is None:
                self.app.log.warning(
                    f"{figure.ref}{figure.suffix} can't be opened, so it isn't sent"
                )
                continue
            passages = [
                passage
                for passage, _ in zip(
                    contexts_of(figure, spoken, _REACH), range(_PASSAGES), strict=False
                )
            ]
            questions.append(Question(picture, figure.alt, passages))
        return questions

    def _confirm(self, provider: Provider, batches: list[list[Question]], count: int) -> bool:
        texts = [ask_for(batch) for batch in batches]
        tokens = None
        if isinstance(provider, AnthropicProvider):
            tokens = sum(
                provider.count_input_tokens(
                    PICTURES_SYSTEM, text, PictureScripts, images=[q.picture for q in batch]
                )
                for text, batch in zip(texts, batches, strict=True)
            )
        return confirm_most(
            self.app,
            provider,
            f"look at {count} picture(s) and write what to say for them",
            PictureScripts.__name__,
            texts,
            tokens,
            each=f"up to {BATCH} pictures",
        )
