"""Find written forms a voice can't read off the page.

Print has marks that are said as words: 3² is "three squared" and a letter
with a prime is "A prime". A speech engine reads the first as "three two" and
drops the prime without a word. Each such form found in the script is entered in the book's
``lexicon.json``, where a person can see it and change it. Where the mark has
one meaning the reading is filled in. Where it has several, the entry holds a
``note`` and no reading, which the lexicon ignores: "G²" may be a power, or the
second edition of a text called G.

Signs the engine does name (°, =, √, π) need no entry.
"""

import re
from collections import Counter

from redaction.base import Script

_FIGURES = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
_POWER = re.compile(r"((?<!\w)(?:\d[\d.,]*|[A-Za-z])|\))(⁻?)([⁰¹²³⁴⁵⁶⁷⁸⁹]+)")
_MARKS = {"\N{PRIME}": "prime", "\N{DOUBLE PRIME}": "double prime"}
_UNITS = {"\N{PRIME}": "minute", "\N{DOUBLE PRIME}": "second"}
_MARK = f"([{''.join(_MARKS)}])"
# Not before a word: there the prime is standing in for an apostrophe.
_PRIME = re.compile(rf"(?<!\w)([A-Za-z]){_MARK}(?![A-Z]?[a-z])")
_MEASURE = re.compile(rf"(°\s*)?(?<![\w.,])(\d+){_MARK}")
_UNNAMED = re.compile(r"(?<=[\w)] )[<>∈∉⊂⊃∠](?= [\w(])|∠(?=[A-Z])")
_YEAR = re.compile(r"1\d{3}|20\d{2}")


def find_notation(script: Script) -> dict[str, dict]:
    """Lexicon entries for the forms in ``script``, the most frequent first."""
    found: dict[str, dict] = {}
    counts: Counter[str] = Counter()

    def enter(term: str, reading: str | None, note: str = "") -> None:
        counts[term] += 1
        if reading and "as" not in found.get(term, {}):
            found[term] = {"as": reading}
        found.setdefault(term, {"note": note})

    for section in script.sections:
        for utterance in section.utterances:
            text = utterance.text
            for match in _POWER.finditer(text):
                enter(match.group(), *_power(*match.groups()))
            for letter, mark in _PRIME.findall(text):
                enter(letter + mark, f"{_named(letter)} {_MARKS[mark]}")
            for degrees, number, mark in _MEASURE.findall(text):
                plural = "" if number == "1" else "s"
                enter(
                    number + mark,
                    f"{number} {_UNITS[mark]}{plural}" if degrees else None,
                    "feet or inches, or minutes or seconds?",
                )
            for sign in _UNNAMED.findall(text):
                enter(sign, None, "the voice skips this sign")
    return {term: {**found[term], "count": count} for term, count in counts.most_common()}


def _named(letter: str) -> str:
    """The letter's own name: alone, "a" would be read as the article."""
    return "eigh" if letter in "Aa" else letter


def _power(base: str, minus: str, raised: str) -> tuple[str | None, str]:
    exponent = raised.translate(_FIGURES)
    if base.isupper():
        return None, "a power, or an edition or version of something named by a letter?"
    if _YEAR.fullmatch(base) and not minus:
        return None, "a power, or a year with a note number after it?"
    said = "" if base == ")" else f"{_named(base)} "
    if not minus and exponent in ("2", "3"):
        return said + ("squared" if exponent == "2" else "cubed"), ""
    return f"{said}to the power of {'minus ' if minus else ''}{exponent}", ""
