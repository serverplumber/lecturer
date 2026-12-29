"""Say what a billed run would cost, and ask before spending it."""

import sys
from collections.abc import Sequence
from pathlib import Path

from kinds import Job
from redaction import Provider, check_budget, price_tokens, render_estimate
from redaction.ledger import Ledger
from redaction.providers import MAX_OUTPUT_TOKENS, Picture, Schema
from redaction.usage import append_usage, new_record


def confirm_job(app, job: Job, llm: Provider) -> bool:
    """Say what a billed job would cost, and ask."""
    if stale := job.stale():
        app.log.warning(stale)
    if app.pargs.provider == "anthropic":
        estimate = job.estimate()
        print(render_estimate(estimate))
        return _confirm_spend(app, estimate)
    # count_tokens (and so the estimate) is Anthropic-only — no
    # identically-named free endpoint exists for OpenAI/local models.
    # The gate still runs, just without a priced estimate to gate on;
    # --budget can't be honoured here, so it errors out rather than
    # silently not applying.
    if app.pargs.budget is not None:
        app.log.error(
            "--budget needs --provider anthropic — there's no free "
            f"token-counting endpoint for {llm.label} to check a "
            "ceiling against."
        )
        return False
    return _confirm_unpriced(app, job.pending(), llm)


def _confirm_spend(app, estimate) -> bool:
    """Gate before any billed --llm call.

    ``--budget`` is a hard ceiling checked first and never bypassed by
    ``--yes``: the two stay orthogonal, ``--yes`` only ever answers the
    question a human would otherwise be asked, never the budget itself.
    Skipped entirely when there's nothing left to spend on (everything
    asked for already cached, and a synopsis already on disk),
    so a fully-cached re-run of --llm never demands an answer for a
    no-op.
    """
    if estimate.remaining_paragraphs == 0 and estimate.synopsis_tokens == 0:
        return True
    if app.pargs.budget is not None:
        refusal = check_budget(estimate, app.pargs.budget)
        if refusal is not None:
            app.log.error(f"refusing to spend: {refusal}")
            return False
    return _ask_to_proceed(app)


def _confirm_unpriced(app, steps: list[str], provider: Provider) -> bool:
    """Same gate as ``_confirm_spend``, for a provider with no priced estimate.

    Only reached for a non-Anthropic provider, where the estimate can't
    run at all (no free ``count_tokens``-equivalent) — see ``confirm_job``.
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
    return _ask_to_proceed(app)


def _ask_to_proceed(app) -> bool:
    if standing := Ledger().standing():
        print(f"By the log there is around ${standing.expected:.2f} of credit left.")
    if app.pargs.yes:
        return True
    if not sys.stdin.isatty():
        app.log.error(
            "this needs confirmation before spending anything, and the "
            "session isn't interactive — pass --yes to confirm without a prompt."
        )
        return False
    try:
        answer = input("Proceed with this spend? [y/N] ")
    except EOFError:
        answer = ""
    if answer.strip().lower() not in ("y", "yes"):
        app.log.error("aborted before spending anything.")
        return False
    return True


def confirm_most(
    app,
    provider: Provider,
    action: str,
    task: str,
    texts: list[str],
    tokens: int | None,
    each: str = "one story",
) -> bool:
    """The same gate for one call per text, whose answers can only be bounded.

    ``tokens`` is the counted input for all of them, or ``None`` when the
    provider can't count for free. ``--budget`` is held against the most the
    run could cost.
    """
    times = "once" if len(texts) == 1 else f"{len(texts)} times, {each} at a time"
    said = f"This will {action}, {times}, on {provider.label}."
    model = provider.label.partition("/")[2]
    reading = None if tokens is None else price_tokens(model, input_tokens=tokens)
    writing = price_tokens(model, output_tokens=MAX_OUTPUT_TOKENS * len(texts))
    if reading is None or writing is None:
        if app.pargs.budget is not None:
            app.log.error(f"--budget can't be checked: there is no price for {provider.label}")
            return False
        print(f"{said} The cost can't be worked out in advance.")
        return _ask_to_proceed(app)
    most = reading + writing
    usual = Ledger().usual_output(provider.label, task)
    likely = price_tokens(model, output_tokens=round(usual[0] * len(texts))) if usual else None
    if usual is not None and likely is not None:
        print(
            f"{said} It should cost around ${reading + likely:.2f}, going by {usual[1]} "
            f"earlier, and can't cost more than ${most:.2f}."
        )
    else:
        print(
            f"{said} Reading costs around ${reading:.2f} ({tokens} tokens). The answer costs "
            f"extra, and can't bring the total above ${most:.2f}."
        )
    if app.pargs.budget is not None and most > app.pargs.budget:
        app.log.error(
            f"refusing to spend: it could reach ${most:.2f}, over your "
            f"${app.pargs.budget:.2f} budget."
        )
        return False
    return _ask_to_proceed(app)


def ask_and_record(
    app,
    provider: Provider,
    record: Path,
    system: str,
    request: str,
    schema: type[Schema],
    images: Sequence[Picture] = (),
) -> Schema | None:
    """One billed call, entered in the ``record`` file, with its cost in the log."""
    names = (
        "input_tokens",
        "output_tokens",
        "truncated",
        "cache_creation_input_tokens",
        "cache_read_input_tokens",
    )
    before = {name: getattr(provider, name, 0) for name in names}
    answer = provider.ask(system, request, schema, images=images)
    spent = {name: getattr(provider, name, 0) - before[name] for name in names}
    append_usage(record, new_record(provider_label=provider.label, calls=1, **spent))
    dollars = price_tokens(
        provider.label.partition("/")[2],
        input_tokens=spent["input_tokens"],
        output_tokens=spent["output_tokens"],
    )
    cost = f"${dollars:.2f}" if dollars is not None else "no pricing on file"
    app.log.info(
        f"billed {spent['input_tokens']} input + {spent['output_tokens']} output tokens "
        f"on {provider.label} (real cost: {cost})"
    )
    return answer
