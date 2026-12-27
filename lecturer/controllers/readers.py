"""Building the catalogue of readers that casting draws on."""

from collections.abc import Iterator
from functools import partial
from pathlib import Path

from cement import Controller

from recitation import scouting
from recitation.casting import CATALOGUE, MLS_NAMES, CastingError, Reader
from recitation.scouting import Stretch

_CACHE = Path.home() / ".cache" / "lecturer" / "readers"
_TELL = 25  # readers between one word of progress and the next


class FindReaders(Controller):
    class Meta:
        label = "find-readers"
        stacked_on = "base"
        stacked_type = "nested"
        help = "list recorded readers for draft-voices and audition to cast from"
        description = (
            "Go through two open collections of audiobook volunteers and list who could be "
            "imitated: people reading in English, people reading in other languages, and "
            f"people who recorded in both. The list is {CATALOGUE}, shared by every book. "
            "Readers already on it stay as they are, except that a second language is added "
            "to those who have one. Costs nothing; the first run downloads about 120 MB."
        )
        arguments = [
            (
                ["--languages"],
                {
                    "help": f"which languages besides English: {', '.join(MLS_NAMES)} "
                    "(default: all of them)",
                    "nargs": "+",
                    "choices": list(MLS_NAMES),
                    "default": list(MLS_NAMES),
                    "metavar": "CODE",
                },
            ),
            (
                ["--bilingual"],
                {
                    "help": "only look for people who recorded in English and another language",
                    "action": "store_true",
                },
            ),
        ]

    def _default(self):
        try:
            self._find()
        except CastingError as error:
            self.app.log.error(str(error))
            self.app.exit_code = 1

    def _find(self) -> None:
        log = self.app.log.info
        _CACHE.mkdir(parents=True, exist_ok=True)
        listed = scouting.load(CATALOGUE)
        log("reading about the English readers")
        usual, everyone, english = scouting.english(_CACHE)
        if not self.app.pargs.bilingual:
            new = {reader.id: reader for reader in usual if reader.id not in listed}
            listed |= new
            scouting.save(CATALOGUE, listed.values())
            log(f"English: {len(new)} new reader(s)")
        failed = 0
        for tongue in self.app.pargs.languages:
            name = MLS_NAMES[tongue].capitalize()
            log(f"looking for who reads in {name}")
            found = scouting.abroad(tongue, _CACHE)
            both = [
                listed.get(who, everyone[who])
                for who in found
                if who in everyone and not (who in listed and listed[who].also)
            ]
            failed += self._add(
                listed,
                f"{name} and English",
                scouting.each(partial(_bilingual, tongue, found), both),
                len(both),
            )
            if self.app.pargs.bilingual:
                continue
            only = [who for who in found if who not in english and who not in listed]
            failed += self._add(
                listed,
                f"{name} only",
                scouting.each(partial(_native, tongue, found), only),
                len(only),
            )
        log(f"{len(listed)} reader(s) in {CATALOGUE}")
        if failed:
            log(f"{failed} couldn't be fetched; run this again for them")

    def _add(
        self,
        listed: dict[str, Reader],
        who: str,
        results: Iterator[Reader | CastingError | None],
        count: int,
    ) -> int:
        """List the readers as they are found, and say how many couldn't be fetched."""
        added = failed = 0
        try:
            for number, result in enumerate(results, 1):
                if isinstance(result, Reader):
                    listed[result.id] = result
                    added += 1
                elif result is not None:
                    failed += 1
                if number % _TELL == 0 and number < count:
                    self.app.log.info(f"{who}: {number} of {count} looked at")
        finally:  # so that stopping keeps what there is
            scouting.save(CATALOGUE, listed.values())
        self.app.log.info(f"{who}: {added} reader(s) added")
        return failed


def _bilingual(tongue: str, found: dict[str, list[Stretch]], reader: Reader) -> Reader | None:
    return scouting.bilingual(reader, tongue, found[reader.id])


def _native(tongue: str, found: dict[str, list[Stretch]], who: str) -> Reader | None:
    return scouting.native(who, tongue, found[who])
