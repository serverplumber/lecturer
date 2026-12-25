from cement import Controller

from redaction.ledger import Ledger


class Credits(Controller):
    class Meta:
        label = "credits"
        stacked_on = "base"
        stacked_type = "nested"
        help = "(optional) show Anthropic credit spent, and check it against the balance"
        description = (
            "Every paid Anthropic call is logged with its cost. The balance can't be "
            "looked up by a program, so read it off the Console (Plans & Billing) and "
            "enter it with --balance: this says whether it matches the log. Enter "
            "purchases with --added first."
        )
        arguments = [
            (
                ["--balance"],
                {
                    "help": "the balance the Console shows now",
                    "dest": "balance",
                    "metavar": "DOLLARS",
                    "type": float,
                },
            ),
            (
                ["--added"],
                {
                    "help": "credit bought since the last balance was entered",
                    "dest": "added",
                    "metavar": "DOLLARS",
                    "type": float,
                },
            ),
        ]

    def _default(self):
        ledger = Ledger()
        if self.app.pargs.added is not None:
            ledger.add_credit(self.app.pargs.added)
        before = ledger.standing()
        if self.app.pargs.balance is not None:
            ledger.state_balance(self.app.pargs.balance)
            print(f"Balance of ${self.app.pargs.balance:.2f} entered.")
            if before is not None:
                print(_compared(before.expected, self.app.pargs.balance, before.since))
        elif before is None:
            print("No balance entered yet: read it off the Console and use --balance.")
        else:
            added = f" ${before.added:.2f} was added and" if before.added else ""
            print(
                f"The balance was ${before.stated:.2f} on {before.since[:10]}. Since then"
                f"{added} {before.calls} call(s) cost ${before.spent:.2f}, so it should "
                f"now be around ${before.expected:.2f}."
            )
        for book, dollars in sorted(ledger.by_book().items(), key=lambda item: -item[1]):
            print(f"{book}: ${dollars:.2f}")
        print(f"The log is {ledger.path}")


def _compared(expected: float, stated: float, since: str) -> str:
    gap = expected - stated
    if abs(gap) < 0.05:
        return f"That matches everything logged since {since[:10]}."
    if gap > 0:
        return (
            f"The log expected ${expected:.2f}, so ${gap:.2f} has gone since {since[:10]} "
            "that Lecturer didn't spend."
        )
    return f"That is ${-gap:.2f} more than the log expected; use --added for credit bought."
