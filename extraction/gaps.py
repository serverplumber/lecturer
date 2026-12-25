"""Scene breaks a novel shows only by its layout.

HTML has an element for a change of scene, ``<hr>``, and publishers mostly
don't use it. They do what print does: leave a gap, and set the paragraph
after it flush where the others are indented. The markup says nothing but a
class name, which can't be read as a word: one publisher opens its scenes
with ``p.extract``, another with ``p.noindentt``, a letter away from the
``p.noindent`` that opens its chapters. What the reader sees is in the
stylesheet, so that is what this reads.

**Expect an arms race, as with citations.** Nothing standard is being parsed
here, only what each publisher's typesetter happened to do, so the next book
will do something else. Take the same line as ``redaction/elocution/``: add
a rule when a real book needs it, record which one, and miss a break rather
than invent one. Validated against two publishers' files, from Random House
and Profile. Known to be missed:

- a gap made of an empty paragraph. One converted novel means a break by it
  and another scatters them mid-scene;
- a book that indents nothing, where a flush paragraph says nothing;
- a new scene that keeps its indent, which one of the two books also uses
  between messages in a single conversation;
- anything set by ``@media`` or ``@import``, or with a font size that makes
  one em unlike another.

Known to be mistaken for a break: a quotation or letter set flush, with a
gap, at the full width of the text.
"""

import posixpath
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from itertools import pairwise
from urllib.parse import unquote

import cssselect
import tinycss2
from bs4 import BeautifulSoup, Tag
from soupsieve import SelectorSyntaxError

from extraction.base import is_ornament

# How much wider than the book's usual gap, in ems, one has to be to notice.
_NOTICEABLE = 0.5
_EMS = {"em": 1.0, "rem": 1.0, "ex": 0.5, "px": 1 / 16, "pt": 1 / 12, "%": 0.35}
_SIDES = ("top", "right", "bottom", "left")
_INHERITED = ("text-indent", "text-align")
_LEAF_TAGS = ("h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote", "div", "hr")
# What a reader does with these when the book's stylesheet is silent.
_DEFAULTS = "p { margin: 1em 0 } blockquote { margin: 1em 2.5em }"

type _Priority = tuple[bool, tuple[int, int, int], int]


@dataclass
class _Style:
    """The properties declared for one element, each with what won it."""

    values: dict[str, str | float] = field(default_factory=dict)
    priorities: dict[str, _Priority] = field(default_factory=dict)

    def declare(self, name: str, value: str | float, priority: _Priority) -> None:
        if name not in self.priorities or priority >= self.priorities[name]:
            self.values[name] = value
            self.priorities[name] = priority

    def length(self, name: str) -> float:
        value = self.values.get(name, 0.0)
        return value if isinstance(value, float) else 0.0


@dataclass
class _Paragraph:
    tag: Tag
    indent: float
    top: float
    bottom: float
    edge: float
    aligned: str


def find_gaps(archive: zipfile.ZipFile, paths: list[str], soups: list[BeautifulSoup]) -> list[Tag]:
    """The paragraphs that open a new scene after a gap, across the whole book.

    What is usual is judged over the book, not the file: a short chapter
    may hold nothing but its opening paragraph.
    """
    runs = [
        run
        for path, soup in zip(paths, soups, strict=True)
        for run in _runs(soup, _styles(archive, path, soup))
    ]
    everything = [paragraph for run in runs for paragraph in run]
    indented = sum(paragraph.indent > 0 for paragraph in everything)
    if indented <= len(everything) / 2:
        return []
    pairs = [pair for run in runs for pair in pairwise(run)]
    gaps = [round(max(before.bottom, after.top), 2) for before, after in pairs]
    if not gaps:
        return []
    [(usual, _)] = Counter(gaps).most_common(1)
    return [
        after.tag
        for (before, after), gap in zip(pairs, gaps, strict=True)
        if gap >= usual + _NOTICEABLE
        and after.indent == 0
        and after.edge == before.edge
        and "center" not in (before.aligned, after.aligned)
        and "right" not in (before.aligned, after.aligned)
    ]


def _runs(soup: BeautifulSoup, styles: dict[int, _Style]) -> list[list[_Paragraph]]:
    """The document's paragraphs, in runs with nothing else between them.

    A heading, an ornament, a rule or a picture already divides the text, so
    a gap beside one says nothing more.
    """
    runs: list[list[_Paragraph]] = [[]]
    for tag in soup.find_all(_LEAF_TAGS):
        if tag.find(_LEAF_TAGS) is not None:
            continue
        text = tag.get_text(strip=True)
        if tag.name == "p" and text and not is_ornament(text):
            runs[-1].append(_paragraph(tag, styles))
        elif text or tag.name == "hr" or tag.find(["img", "svg"]) is not None:
            runs.append([])
    return runs


def _paragraph(tag: Tag, styles: dict[int, _Style]) -> _Paragraph:
    own = styles.get(id(tag), _Style())
    ancestry = [own, *(styles[id(p)] for p in tag.parents if id(p) in styles)]
    inherited = {
        name: next((style.values[name] for style in ancestry if name in style.values), None)
        for name in _INHERITED
    }
    indent = inherited["text-indent"]
    return _Paragraph(
        tag=tag,
        indent=indent if isinstance(indent, float) else 0.0,
        top=own.length("margin-top"),
        bottom=own.length("margin-bottom"),
        edge=round(sum(s.length("margin-left") + s.length("padding-left") for s in ancestry), 2),
        aligned=str(inherited["text-align"] or ""),
    )


def _styles(archive: zipfile.ZipFile, path: str, soup: BeautifulSoup) -> dict[int, _Style]:
    """The declared styles that matter here, by the ``id()`` of each element."""
    styles: dict[int, _Style] = {}
    order = 0
    for sheet in (_DEFAULTS, *_sheets(archive, path, soup)):
        for rule in tinycss2.parse_stylesheet(sheet, skip_comments=True, skip_whitespace=True):
            if rule.type != "qualified-rule":
                continue
            declared = _declarations(rule.content)
            if not declared:
                continue
            order += 1
            for selector in _selectors(tinycss2.serialize(rule.prelude)):
                # The defaults come first and lose to anything the book says.
                weight = selector.specificity() if sheet is not _DEFAULTS else (-1, 0, 0)
                for tag in _matches(soup, selector.canonical()):
                    style = styles.setdefault(id(tag), _Style())
                    for name, value, important in declared:
                        style.declare(name, value, (important, weight, order))
    for tag in soup.find_all(style=True):
        for name, value, important in _declarations(str(tag["style"])):
            styles.setdefault(id(tag), _Style()).declare(
                name, value, (important, (1000, 0, 0), order + 1)
            )
    return styles


def _sheets(archive: zipfile.ZipFile, path: str, soup: BeautifulSoup) -> list[str]:
    """The document's stylesheets in order, linked and embedded."""
    names = set(archive.namelist())
    sheets = []
    for tag in soup.find_all(["link", "style"]):
        if tag.name == "style":
            sheets.append(tag.get_text())
            continue
        rel, href = tag.get("rel") or [], str(tag.get("href") or "")
        name = posixpath.normpath(posixpath.join(posixpath.dirname(path), unquote(href)))
        if "stylesheet" in rel and name in names:
            sheets.append(archive.read(name).decode("utf-8", errors="replace"))
    return sheets


def _selectors(prelude: str) -> list[cssselect.Selector]:
    try:
        return cssselect.parse(prelude)
    except cssselect.SelectorError:
        return []


def _matches(soup: BeautifulSoup, selector: str) -> list[Tag]:
    try:
        return soup.select(selector)
    except (SelectorSyntaxError, NotImplementedError):
        return []


def _declarations(content) -> list[tuple[str, str | float, bool]]:
    """The indents, margins and alignment declared, shorthands spelled out."""
    found: list[tuple[str, str | float, bool]] = []
    for node in tinycss2.parse_blocks_contents(content, skip_comments=True, skip_whitespace=True):
        if node.type != "declaration":
            continue
        name = node.lower_name
        values = [token for token in node.value if token.type not in ("whitespace", "comment")]
        if name == "text-align" and values and values[0].type == "ident":
            found.append((name, values[0].lower_value, node.important))
        elif name in ("margin", "padding"):
            lengths = [_ems(value) for value in values]
            if 1 <= len(lengths) <= 4:
                # One to four values, going clockwise from the top; a missing
                # one repeats the side opposite.
                top, right, bottom, left = (
                    lengths[0],
                    lengths[1 % len(lengths)],
                    lengths[2] if len(lengths) > 2 else lengths[0],
                    lengths[3] if len(lengths) > 3 else lengths[1 % len(lengths)],
                )
                sides = zip(_SIDES, (top, right, bottom, left), strict=True)
                found.extend((f"{name}-{side}", v, node.important) for side, v in sides)
        elif (
            name.startswith(("text-indent", "margin-", "padding-"))
            and values
            and values[0].type != "ident"
        ):
            found.append((name, _ems(values[0]), node.important))
    return found


def _ems(token) -> float:
    if token.type == "dimension":
        return float(token.value) * _EMS.get(token.lower_unit, 0.0)
    if token.type == "percentage":
        return float(token.value) * _EMS["%"]
    return 0.0
