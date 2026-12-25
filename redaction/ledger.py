"""Every paid call, and the balance whenever someone reads it off the Console.

Anthropic has no way for a program to ask what credit is left, so the log
holds both halves: what our own calls cost, and what the balance was said to
be. If the balance falls faster than the calls explain, something else is
spending it, or it is expiring, and each call's request id and organisation
are there to show Anthropic.

One file for the whole machine, since the credit is shared by every book.
Costs use this project's own price table (``estimate.py``), not an invoice.
"""

import json
import os
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from redaction.providers import AnthropicProvider, Call, family_label


def ledger_path() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    return Path(base) / "lecturer" / "credits.jsonl"


@dataclass(frozen=True)
class Standing:
    """What the log says is left, counting from the last balance read."""

    stated: float
    since: str
    added: float
    spent: float
    calls: int

    @property
    def expected(self) -> float:
        return self.stated + self.added - self.spent


class Ledger:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or ledger_path()

    def watch(self, provider: AnthropicProvider, book: str) -> None:
        """Log every call ``provider`` makes from now on."""
        provider.on_call = lambda call: self.record(call, book)

    def record(self, call: Call, book: str) -> None:
        # Imported here: estimate.py reads this log for its averages.
        from redaction.estimate import price_tokens

        dollars = price_tokens(
            call.model,
            input_tokens=call.input_tokens,
            output_tokens=call.output_tokens,
            cache_creation_tokens=call.cache_creation_input_tokens,
            cache_read_tokens=call.cache_read_input_tokens,
        )
        self._append(
            "call",
            book=book,
            task=call.task,
            provider_label=call.label,
            input_tokens=call.input_tokens,
            output_tokens=call.output_tokens,
            cache_creation_input_tokens=call.cache_creation_input_tokens,
            cache_read_input_tokens=call.cache_read_input_tokens,
            dollars=None if dollars is None else round(dollars, 6),
            outcome=call.outcome,
            request_id=call.request_id,
            organization=call.organization,
        )

    def state_balance(self, dollars: float) -> None:
        self._append("balance", dollars=dollars)

    def add_credit(self, dollars: float) -> None:
        self._append("added", dollars=dollars)

    def entries(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text().splitlines() if line.strip()]

    def standing(self) -> Standing | None:
        """``None`` until a balance has been entered."""
        entries = self.entries()
        stated = [at for at, entry in enumerate(entries) if entry["kind"] == "balance"]
        if not stated:
            return None
        start = entries[stated[-1]]
        later = entries[stated[-1] + 1 :]
        calls = [entry for entry in later if entry["kind"] == "call"]
        return Standing(
            stated=start["dollars"],
            since=start["timestamp"],
            added=sum(entry["dollars"] for entry in later if entry["kind"] == "added"),
            spent=sum(entry["dollars"] or 0 for entry in calls),
            calls=len(calls),
        )

    def by_book(self) -> dict[str, float]:
        """Dollars spent on each book over the whole log."""
        totals: dict[str, float] = defaultdict(float)
        for entry in self.entries():
            if entry["kind"] == "call":
                totals[entry["book"]] += entry["dollars"] or 0
        return dict(totals)

    def usual_output(self, label: str, task: str) -> tuple[float, int] | None:
        """The average answer in tokens for this kind of call, and from how many."""
        sizes = [
            entry["output_tokens"]
            for entry in self.entries()
            if entry["kind"] == "call"
            and entry["outcome"] == "answered"
            and entry["task"] == task
            and family_label(entry["provider_label"]) == family_label(label)
        ]
        return (sum(sizes) / len(sizes), len(sizes)) if sizes else None

    def _append(self, kind: str, **fields: object) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        entry = {"kind": kind, "timestamp": datetime.now(UTC).isoformat(), **fields}
        with self.path.open("a") as handle:
            handle.write(json.dumps(entry) + "\n")
