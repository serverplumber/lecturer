import sys

from cement import Controller

from kinds import Job, billed_variant, load_type, variant_named
from lecturer.arguments import _OUTPUT_ARGUMENT, _PROVIDER_ARGUMENTS
from lecturer.phases import _elocution_dir, _extract_phase, _provider, _redact_phase
from lecturer.workdir import _existing_workdir
from redaction import (
    DEFAULT_MODELS,
    TAGGING_MODELS,
    Provider,
    ProviderError,
    check_budget,
    render_estimate,
)


class Redact(Controller):
    class Meta:
        label = "redact"
        stacked_on = "base"
        stacked_type = "nested"
        help = "2. rework the extraction into redactions/<variant>/"
        description = (
            "Rework the extracted text, layer by layer, into a spoken script. "
            "The weaver decides the variant: notes dropped (book, the default), "
            "woven by the LLM glossator (--llm -> glossed), or verbatim "
            "(--verbatim-notes -> verbatim)."
        )
        arguments = [
            _OUTPUT_ARGUMENT,
            (
                ["--llm"],
                {
                    "help": "weave footnotes in as spoken digressions with the LLM "
                    "glossator (billed API calls; cached in the work dir)",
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
            (
                ["--budget"],
                {
                    "help": "refuse to run --llm if the estimated cost exceeds this many "
                    "dollars (checked against whatever part of the estimate is actually "
                    "priced; a hard ceiling, not overridden by --yes)",
                    "dest": "budget",
                    "metavar": "DOLLARS",
                    "type": float,
                },
            ),
            (
                ["--yes"],
                {
                    "help": "skip the interactive confirmation before --llm spends "
                    "anything (for scripted/non-interactive runs); --budget still applies",
                    "action": "store_true",
                    "dest": "yes",
                },
            ),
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
        if self.app.pargs.verbatim_notes:
            variant = variant_named(kind, "verbatim")
        if self.app.pargs.llm:
            variant = billed_variant(kind)
        try:
            llm = _provider(self.app, DEFAULT_MODELS) if variant.billed else None
            job = kind.job(
                extraction,
                directory,
                variant,
                llm=llm,
                tagger=_provider(self.app, TAGGING_MODELS) if self.app.pargs.interpret else None,
                elocution_dir=_elocution_dir(self.app),
                log=self.app.log.info,
            )
            if llm is not None:
                if not self._confirm(job, llm):
                    self.app.exit_code = 1
                    return
                job.prepare()
        except ProviderError as error:
            self.app.log.error(str(error))
            self.app.exit_code = 1
            return
        _redact_phase(self.app, directory, job)

    def _confirm(self, job: Job, llm: Provider) -> bool:
        """Say what a billed job would cost, and ask."""
        if stale := job.stale():
            self.app.log.warning(stale)
        if self.app.pargs.provider == "anthropic":
            estimate = job.estimate()
            print(render_estimate(estimate))
            return self._confirm_spend(estimate)
        # count_tokens (and so the estimate) is Anthropic-only — no
        # identically-named free endpoint exists for OpenAI/local models.
        # The gate still runs, just without a priced estimate to gate on;
        # --budget can't be honoured here, so it errors out rather than
        # silently not applying.
        if self.app.pargs.budget is not None:
            self.app.log.error(
                "--budget needs --provider anthropic — there's no free "
                f"token-counting endpoint for {llm.label} to check a "
                "ceiling against."
            )
            return False
        return self._confirm_unpriced_spend(job.pending(), llm)

    def _confirm_spend(self, estimate) -> bool:
        """Gate before any billed --llm call.

        ``--budget`` is a hard ceiling checked first and never bypassed by
        ``--yes``: the two stay orthogonal, ``--yes`` only ever answers the
        question a human would otherwise be asked, never the budget itself.
        Skipped entirely when there's nothing left to spend on (every
        annotated paragraph already cached and a synopsis already on disk),
        so a fully-cached re-run of --llm never demands an answer for a
        no-op.
        """
        if estimate.remaining_paragraphs == 0 and estimate.synopsis_tokens == 0:
            return True
        if self.app.pargs.budget is not None:
            refusal = check_budget(estimate, self.app.pargs.budget)
            if refusal is not None:
                self.app.log.error(f"refusing to spend: {refusal}")
                return False
        return self._ask_to_proceed()

    def _confirm_unpriced_spend(self, steps: list[str], provider: Provider) -> bool:
        """Same gate as ``_confirm_spend``, for a provider with no priced estimate.

        Only reached for a non-Anthropic provider, where the estimate can't
        run at all (no free ``count_tokens``-equivalent) — see ``_confirm``.
        ``--budget`` is refused before this is ever called, so there's nothing
        left to check here beyond the human.
        """
        if not steps:
            return True
        print(
            f"This run will {' and '.join(steps)} on {provider.label}. No free "
            "token-counting endpoint exists for this provider, so the cost can't be "
            "estimated in advance — check gloss_usage.jsonl after the run for what it "
            "actually cost."
        )
        return self._ask_to_proceed()

    def _ask_to_proceed(self) -> bool:
        if self.app.pargs.yes:
            return True
        if not sys.stdin.isatty():
            self.app.log.error(
                "redact --llm needs confirmation before spending anything, and this "
                "session isn't interactive — pass --yes to confirm without a prompt."
            )
            return False
        try:
            answer = input("Proceed with this spend? [y/N] ")
        except EOFError:
            answer = ""
        if answer.strip().lower() not in ("y", "yes"):
            self.app.log.error("aborted before spending anything.")
            return False
        return True
