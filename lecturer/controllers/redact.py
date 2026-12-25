from cement import Controller

from kinds import KindError, billed_variant, load_type, variant_named
from lecturer.arguments import (
    _OUTPUT_ARGUMENT,
    _PROVIDER_ARGUMENTS,
    _SECTIONS_ARGUMENT,
    _SPENDING_ARGUMENTS,
)
from lecturer.phases import (
    _elocution_dir,
    _extract_phase,
    _provider,
    _redact_phase,
    _section_skip,
)
from lecturer.spend import confirm_job
from lecturer.workdir import _existing_workdir
from redaction import (
    DEFAULT_MODELS,
    TAGGING_MODELS,
    ProviderError,
)


class Redact(Controller):
    class Meta:
        label = "redact"
        stacked_on = "base"
        stacked_type = "nested"
        help = "2. rework the extraction into redactions/<variant>/"
        description = (
            "Rework the extracted text, layer by layer, into a spoken script. "
            "The flags decide the variant: a plain reading (book, the default), "
            "one glossed by a model (--llm -> glossed), or a monograph with "
            "every note read out (--verbatim-notes -> verbatim). --sections "
            "limits what --llm spends on; the script still covers the whole book."
        )
        arguments = [
            _OUTPUT_ARGUMENT,
            (
                ["--llm"],
                {
                    "help": "gloss with a model: a monograph's footnotes become spoken "
                    "digressions, a novel's lines get their speakers (billed API "
                    "calls; cached in the work dir)",
                    "action": "store_true",
                    "dest": "llm",
                },
            ),
            (
                ["--verbatim-notes"],
                {
                    "help": "weave every footnote in verbatim at its anchor "
                    "(inspection mode; unpleasant listening)",
                    "action": "store_true",
                    "dest": "verbatim_notes",
                },
            ),
            (
                ["--interpret"],
                {
                    "help": "tag Latin-alphabet language switches (loanwords, Latin "
                    "phrases, names) with the LLM (cheap model by default; cached)",
                    "action": "store_true",
                    "dest": "interpret",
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
        extraction = _extract_phase(self.app, directory, None)
        if extraction is None:
            return
        kind = load_type(directory)
        variant = kind.default
        sections = self.app.pargs.sections
        try:
            if self.app.pargs.verbatim_notes:
                variant = variant_named(kind, "verbatim")
            if self.app.pargs.llm:
                variant = billed_variant(kind)
            llm = _provider(self.app, DEFAULT_MODELS) if variant.billed else None
            job = kind.job(
                extraction,
                directory,
                variant,
                llm=llm,
                tagger=_provider(self.app, TAGGING_MODELS) if self.app.pargs.interpret else None,
                elocution_dir=_elocution_dir(self.app),
                skip=_section_skip(kind, sections) if sections and variant.billed else None,
                log=self.app.log.info,
            )
            if llm is not None:
                if not confirm_job(self.app, job, llm):
                    self.app.exit_code = 1
                    return
                job.prepare()
        except (KindError, ProviderError) as error:
            self.app.log.error(str(error))
            self.app.exit_code = 1
            return
        _redact_phase(self.app, directory, job)
