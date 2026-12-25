from cement import Controller

from kinds import KindError, billed_variant, load_type
from lecturer.arguments import _OUTPUT_ARGUMENT, _PROVIDER_ARGUMENTS, _SECTIONS_ARGUMENT
from lecturer.phases import _extract_phase, _provider, _section_skip
from lecturer.workdir import _existing_workdir
from redaction import DEFAULT_MODELS, ProviderError, render_estimate


class EstimateGloss(Controller):
    class Meta:
        label = "estimate-gloss"
        stacked_on = "base"
        stacked_type = "nested"
        help = "(optional) print a real cost estimate for redact --llm, without spending anything"
        description = (
            "Compute and print what the remaining redact --llm work would cost, using "
            "count_tokens (free) for input and this book's own gloss_usage.jsonl call "
            "history for output. Spends nothing. Anthropic only for now."
        )
        arguments = [_OUTPUT_ARGUMENT, _SECTIONS_ARGUMENT, *_PROVIDER_ARGUMENTS]

    def _default(self):
        directory = _existing_workdir(self.app)
        if directory is None:
            return
        if self.app.pargs.provider != "anthropic":
            self.app.log.error(
                "estimate-gloss only supports --provider anthropic for now "
                "(no free token-counting endpoint for OpenAI)"
            )
            self.app.exit_code = 1
            return
        kind = load_type(directory)
        try:
            variant = billed_variant(kind)
            provider = _provider(self.app, DEFAULT_MODELS)
        except (KindError, ProviderError) as error:
            self.app.log.error(str(error))
            self.app.exit_code = 1
            return
        extraction = _extract_phase(self.app, directory, None)
        if extraction is None:
            return
        sections = self.app.pargs.sections
        skip = _section_skip(kind, sections) if sections else None
        try:
            job = kind.job(extraction, directory, variant, llm=provider, skip=skip)
            print(render_estimate(job.estimate()))
        except (KindError, ProviderError) as error:
            self.app.log.error(str(error))
            self.app.exit_code = 1
