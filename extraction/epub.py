"""EPUB extraction.

An EPUB is a zip archive of XHTML chapters: ``META-INF/container.xml``
points at an OPF manifest whose spine lists the chapters in reading order.
Footnotes are marked up with ``epub:type`` (footnote/endnote/rearnote) or
DPUB-ARIA ``role`` attributes, anchored in the running text by ``noteref``
links. Books without any semantic markup fall back to the endnotes-chapter
heuristics in :mod:`extraction.endnotes`, and failing that, to a lower-level
reciprocal-link reading (:func:`_pull_href_footnotes`) for notes cross-linked
by nothing but a plain ``<a id=.. href=..>`` pair on each side.
"""

import hashlib
import posixpath
import warnings
import zipfile
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from urllib.parse import unquote
from xml.etree import ElementTree

from bs4 import BeautifulSoup, Comment, Tag

from extraction.base import (
    BIBLIOGRAPHY_TITLE,
    BibliographyEntry,
    Extraction,
    Figure,
    Footnote,
    Marked,
    Metadata,
    SceneBreak,
    Section,
    is_ornament,
    mark_break,
    noteref_marker,
    put_back,
)
from extraction.endnotes import pull_endnotes
from extraction.gaps import find_gaps

_CONTAINER = "META-INF/container.xml"
_CONTAINER_NS = {"c": "urn:oasis:names:tc:opendocument:xmlns:container"}
_OPF_NS = {"opf": "http://www.idpf.org/2007/opf"}
_OPF_URI = _OPF_NS["opf"]
_DC_NS = {"dc": "http://purl.org/dc/elements/1.1/"}

_NOTE_TYPES = frozenset({"footnote", "endnote", "rearnote", "doc-footnote", "doc-endnote"})
_NOTEREF_TYPES = frozenset({"noteref", "doc-noteref"})
_BLOCK_TAGS = [
    *("h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote", "div"),
    *("tr", "caption", "figcaption", "dt", "dd", "pre", "address"),
]
_PICTURE_TAGS = ("img", "svg")
_UNIT_TAGS = [*_BLOCK_TAGS, *_PICTURE_TAGS, "hr"]
_HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_MAX_TITLE_LENGTH = 60

# "3<sup>2</sup>" is not 32. Raised letters ("16<sup>th</sup>") read the same
# on the line, so only figures and signs are kept raised.
_RAISED = {
    "sup": str.maketrans("0123456789+-−=()", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻⁼⁽⁾"),  # noqa: RUF001
    "sub": str.maketrans("0123456789+-−=()", "₀₁₂₃₄₅₆₇₈₉₊₋₋₌₍₎"),  # noqa: RUF001
}
# How Project Gutenberg marks its own notices and licence. They are the
# distributor's words, not the book's.
_WRAPPER_CLASS = "pg-boilerplate"
_WRAPPER_HEADINGS = ("#pg-header-heading", "#pg-footer-heading")


class EpubExtractor:
    def extract(self, document: Path) -> Extraction:
        with zipfile.ZipFile(document) as archive:
            paths = _chapter_paths(archive)
            soups = [BeautifulSoup(archive.read(path), "html.parser") for path in paths]
            leaves = _nav_leaves(archive)
            openings = find_gaps(archive, paths, soups)
            footnotes: list[Footnote] = []
            refs = {ref for soup in soups for ref in _noterefs(soup)}
            for soup in soups:
                footnotes.extend(_pull_footnotes(soup, refs))
                _mark_noterefs(soup)
            if not footnotes:
                footnotes = pull_endnotes(soups)
            if not footnotes:
                footnotes = _pull_href_footnotes(paths, soups)
            if unpaired := sum(_drop_unpaired(soup) for soup in soups):
                warnings.warn(
                    f"{document.name}: nothing in the text points to {unpaired} of its notes, "
                    "so they are left out",
                    stacklevel=2,
                )
            marks = _Marks(archive, gaps={id(tag) for tag in openings})
            if leaves:
                return Extraction(sections=_split_sections(paths, soups, leaves, footnotes, marks))
            bibliography = []
            for soup in soups:
                entries, _ = _pull_bibliography(soup)
                bibliography.extend(entries)
            texts = (_blocks_text(marks.blocks(*file)) for file in zip(paths, soups, strict=True))
            text = "\n\n".join(part for part in texts if part)
            section = Section(
                title="Full text",
                text=text,
                marked=[*footnotes, *marks.found],
                bibliography=bibliography,
            )
            return Extraction(sections=[section])


@dataclass
class _Marks:
    """The breaks and pictures met so far, and what is needed to know one."""

    archive: zipfile.ZipFile
    gaps: set[int]  # the id() of each tag a gap comes before
    breaks: list[SceneBreak] = field(default_factory=list)
    figures: dict[str, Figure] = field(default_factory=dict)

    @property
    def found(self) -> list[Marked]:
        return [*self.breaks, *self.figures.values()]

    def blocks(self, path: str, soup: BeautifulSoup) -> list[tuple[Tag, str]]:
        """One file's paragraphs, with a marker at each break and picture."""
        marked = []
        for tag, text in _top_level_blocks(soup, lambda picture: self._picture(path, picture)):
            if not text or is_ornament(text):
                marked.append((tag, mark_break(text, self.breaks)))
                continue
            if id(tag) in self.gaps:
                marked.append((tag, mark_break("", self.breaks)))
            marked.append((tag, text))
        return self._unframed(marked)

    def _unframed(self, blocks: list[tuple[Tag, str]]) -> list[tuple[Tag, str]]:
        """The same blocks without the breaks right beside a picture.

        A rule or a gap there sets off the picture, not a scene.
        """
        breaks = {entry.marker for entry in self.breaks}
        pictures = {entry.marker for entry in self.figures.values()}
        texts = ["", *(text for _, text in blocks), ""]
        return [
            block
            for block, before, after in zip(blocks, texts, texts[2:], strict=False)
            if block[1] not in breaks or not {before, after} & pictures
        ]

    def _picture(self, path: str, tag: Tag) -> str:
        """The marker for an ``<img>`` or ``<svg>``, or nothing if it has no file."""
        holder = tag.find("image") if tag.name == "svg" else tag
        if holder is None:
            # Drawn in the page itself. The parser lowercases attributes, and
            # SVG's own are case-sensitive.
            image, suffix = str(tag).replace("viewbox=", "viewBox=").encode(), ".svg"
        else:
            source = next((v for k in ("src", "xlink:href", "href") if (v := _attr(holder, k))), "")
            name = posixpath.normpath(posixpath.join(posixpath.dirname(path), unquote(source)))
            try:
                image, suffix = self.archive.read(name), PurePosixPath(name).suffix.lower()
            except KeyError:
                return ""
        ref = hashlib.sha256(image).hexdigest()[:8]
        if ref not in self.figures:
            alt = " ".join(_attr(tag, "alt").split())
            self.figures[ref] = Figure(ref, "", image, suffix, alt)
        return self.figures[ref].marker


def _opf_path(archive: zipfile.ZipFile) -> str:
    """Where the package document lives, as ``META-INF/container.xml`` names it."""
    container = ElementTree.fromstring(archive.read(_CONTAINER))
    rootfile = container.find(".//c:rootfile", _CONTAINER_NS)
    if rootfile is None:
        raise ValueError(f"{_CONTAINER} names no rootfile — not a valid EPUB")
    return rootfile.attrib["full-path"]


def _chapter_paths(archive: zipfile.ZipFile) -> list[str]:
    """Return the archive paths of the spine's XHTML chapters, in reading order.

    ``linear="no"`` itemrefs (a duplicate cover page, the interactive nav
    document itself) are auxiliary, not part of the book's own reading
    order — Couliano's *Eros and Magic* marks both this way, and the nav
    document's own ``<li>`` list would otherwise read as running-text
    paragraphs, one chapter title per "line".
    """
    opf_path = _opf_path(archive)
    opf = ElementTree.fromstring(archive.read(opf_path))
    opf_dir = PurePosixPath(opf_path).parent

    items = {item.attrib["id"]: item for item in opf.findall(".//opf:manifest/opf:item", _OPF_NS)}
    return [
        str(opf_dir / unquote(item.attrib["href"]))
        for ref in opf.findall(".//opf:spine/opf:itemref", _OPF_NS)
        if ref.attrib.get("linear", "yes") != "no"
        and (item := items[ref.attrib["idref"]]).attrib.get("media-type") == "application/xhtml+xml"
    ]


def read_metadata(document: Path) -> Metadata:
    """The OPF's own ``<metadata>`` block: title, author, language, year, publisher.

    A creator's ``opf:role`` decides whether it's an author: authors get no
    role at all as often as they get "aut" explicitly (EPUB2 conventions
    vary), so a missing role defaults to "aut" rather than excluding the
    creator; a translator or other contributor is marked with a different
    role and correctly left out. ``dc:date`` is the book's own publication
    date, not Calibre's conversion timestamp (that lives in a separate
    ``<meta name="calibre:timestamp">``), so its year is trustworthy as-is.
    """
    with zipfile.ZipFile(document) as archive:
        opf_path = _opf_path(archive)
        opf = ElementTree.fromstring(archive.read(opf_path))
    meta = opf.find(".//opf:metadata", _OPF_NS)
    if meta is None:
        return Metadata()
    title = _dc_text(meta, "title")
    authors = [
        creator.text.strip()
        for creator in meta.findall("dc:creator", _DC_NS)
        if creator.text and creator.get(f"{{{_OPF_URI}}}role", "aut") == "aut"
    ]
    date = _dc_text(meta, "date")
    return Metadata(
        title=title,
        author="; ".join(authors) or None,
        language=_dc_text(meta, "language"),
        year=date[:4] if date and date[:4].isdigit() else None,
        publisher=_dc_text(meta, "publisher"),
    )


def read_cover(document: Path) -> bytes | None:
    """The picture the OPF names as the cover: EPUB3 marks the item itself, and
    EPUB2 points to it from a ``<meta name="cover">``."""
    with zipfile.ZipFile(document) as archive:
        opf_path = _opf_path(archive)
        opf = ElementTree.fromstring(archive.read(opf_path))
        named = {
            meta.get("content")
            for meta in opf.findall(".//opf:metadata/opf:meta", _OPF_NS)
            if meta.get("name") == "cover"
        }
        items = opf.findall(".//opf:manifest/opf:item", _OPF_NS)
        marked = [item for item in items if "cover-image" in item.get("properties", "").split()]
        for item in marked or [item for item in items if item.get("id") in named]:
            path = posixpath.join(posixpath.dirname(opf_path), unquote(item.get("href", "")))
            try:
                return archive.read(posixpath.normpath(path))
            except KeyError:
                continue
    return None


def _dc_text(meta: ElementTree.Element, tag: str) -> str | None:
    element = meta.find(f"dc:{tag}", _DC_NS)
    return element.text.strip() if element is not None and element.text else None


_NCX_NS = {"n": "http://www.daisy.org/z3986/2005/ncx/"}


def _nav_leaves(archive: zipfile.ZipFile) -> list[tuple[str, str, str | None]]:
    """The book's chapter/part tree, flattened to its leaves: (title, path, fragment).

    A navPoint with children is a Part, not a chapter — only leaves become
    sections, so a Part heading doesn't swallow every chapter beneath it into
    one section spanning several (this corpus's EPUBs nest chapters three
    navPoints deep: Part > Chapter). Read from the NCX the spine's ``toc``
    attribute names; both EPUBs validated against so far are Calibre/EPUB2
    productions with no EPUB3 nav document to prefer instead, so that path
    isn't built until a real one shows up.
    """
    opf_path = _opf_path(archive)
    opf = ElementTree.fromstring(archive.read(opf_path))
    opf_dir = PurePosixPath(opf_path).parent

    items = {item.attrib["id"]: item for item in opf.findall(".//opf:manifest/opf:item", _OPF_NS)}
    spine = opf.find(".//opf:spine", _OPF_NS)
    ncx_item = items.get(spine.attrib.get("toc")) if spine is not None else None
    if ncx_item is None:
        return []

    ncx_path = str(opf_dir / unquote(ncx_item.attrib["href"]))
    ncx_dir = PurePosixPath(ncx_path).parent
    ncx = ElementTree.fromstring(archive.read(ncx_path))
    top = ncx.findall("./n:navMap/n:navPoint", _NCX_NS)
    return _flatten_navmap(top, ncx_dir)


def _source(point: ElementTree.Element) -> str:
    content = point.find("n:content", _NCX_NS)
    return content.attrib.get("src", "") if content is not None else ""


def _flatten_navmap(
    points: list[ElementTree.Element], base_dir: PurePosixPath, opening: str = ""
) -> list[tuple[str, str, str | None]]:
    """The leaves under ``points``, the first of them starting at ``opening``.

    That is where its parent starts. A Part's heading, or a "Chapter II" with
    the chapter's title nested under it, belongs with what follows it, not at
    the end of the section before.
    """
    leaves: list[tuple[str, str, str | None]] = []
    for point in points:
        label = point.find("n:navLabel/n:text", _NCX_NS)
        source = opening or _source(point)
        if source.endswith(_WRAPPER_HEADINGS):
            continue
        opening = ""
        children = [
            child
            for child in point.findall("n:navPoint", _NCX_NS)
            if not _source(child).endswith(_WRAPPER_HEADINGS)
        ]
        if children:
            leaves.extend(_flatten_navmap(children, base_dir, source))
            continue
        if label is None or label.text is None or not source:
            continue
        path, _, fragment = unquote(source).partition("#")
        leaves.append((" ".join(label.text.split()), str(base_dir / path), fragment or None))
    return leaves


def _attr(tag: Tag, name: str) -> str:
    """A tag's attribute as one string, ``""`` when absent.

    bs4 splits a few multi-valued attributes (``class``, ``rel``, ...) into
    token lists; none read here are among them, but rejoining one keeps the
    result a plain string either way.
    """
    value = tag.get(name)
    if value is None:
        return ""
    return value if isinstance(value, str) else " ".join(value)


def _semantic_types(tag: Tag) -> set[str]:
    """The EPUB/ARIA semantics of a tag; both attributes hold space-separated tokens."""
    return set(_attr(tag, "epub:type").split()) | set(_attr(tag, "role").split())


def _is_note(tag: Tag) -> bool:
    return bool(_semantic_types(tag) & _NOTE_TYPES)


def _is_noteref(tag: Tag) -> bool:
    return bool(_semantic_types(tag) & _NOTEREF_TYPES)


def _noterefs(soup: BeautifulSoup) -> list[str]:
    """The ids that anchors marked as note references point to."""
    return [_attr(anchor, "href").rpartition("#")[2] for anchor in soup.find_all(_is_noteref)]


def _pull_footnotes(soup: BeautifulSoup, refs: set[str]) -> list[Footnote]:
    """Detach the footnote elements that ``refs`` name, and return them.

    A note may be marked as one while the anchor in the text is a plain link
    (Sloterdijk's *You Must Change Your Life*). Those stay where they are, for
    the ways of pairing that don't rely on the marking.
    """
    notes = []
    for element in soup.find_all(_is_note):
        if (ref := _attr(element, "id")) in refs:
            element.extract()
            notes.append(Footnote(ref=ref, text=element.get_text(" ", strip=True)))
    return notes


def _drop_unpaired(soup: BeautifulSoup) -> int:
    """Detach the notes no way of pairing could place; return how many there were."""
    unpaired = soup.find_all(_is_note)
    for element in unpaired:
        element.extract()
    return len(unpaired)


def _pull_bibliography(soup: BeautifulSoup) -> tuple[list[BibliographyEntry], str | None]:
    """Detach a bibliography chapter's entries and return them, verbatim.

    Unlike the PDF path, there's no hanging-indent geometry to reconstruct:
    an EPUB paragraph already bounds one entry, since the source never lost
    that structure the way a PDF's text layer does. Just find the heading
    and take the ``<p>``/``<li>`` siblings that follow it, stopping at the
    next heading (or the file's end) so a chapter that bundles the
    bibliography with something else (an index, an afterword) doesn't bleed
    into this list.

    A real chapter title is short; a body paragraph that happens to contain
    the word "references" in passing ("her speech was filled with
    references…", a real match found in this corpus) is not — some EPUB
    conversions mistag long paragraphs as heading elements, so title length
    is checked alongside the word match rather than trusting the tag alone.

    A long entry can itself land as two ``<p>`` elements (a source-line-wrap
    the conversion turned into a paragraph break, seen in 11 of this
    corpus's 112 entries) — a paragraph that doesn't end in terminal
    punctuation is a continuation of the previous one, not a new entry, the
    same call ``SeamMender`` makes for prose torn by a page break.

    Also returns the heading's own fragment id (or ``None``), read before
    it's extracted — the caller uses it to attribute these entries to the
    right leaf section when a file holds more than one.
    """
    heading = soup.find(
        lambda tag: (
            tag.name in _HEADING_TAGS
            and len(title := tag.get_text(" ", strip=True)) <= _MAX_TITLE_LENGTH
            and BIBLIOGRAPHY_TITLE.search(title) is not None
        )
    )
    if heading is None:
        return [], None
    heading_id = _attr(heading, "id") or None
    texts: list[str] = []
    for sibling in list(heading.find_next_siblings()):
        if sibling.name in _HEADING_TAGS:
            break
        if sibling.name in ("p", "li") and (text := sibling.get_text(" ", strip=True)):
            if texts and not _ends_entry(texts[-1]):
                texts[-1] = f"{texts[-1]} {text}"
            else:
                texts.append(text)
        sibling.extract()
    heading.extract()
    return [BibliographyEntry(text=text) for text in texts], heading_id


def _ends_entry(text: str) -> bool:
    return text.rstrip("\"'’”").endswith((".", "?", "!"))  # noqa: RUF001


def _mark_noterefs(soup: BeautifulSoup) -> None:
    """Replace footnote anchors with ``[^ref]`` markers tying them to their notes."""
    for anchor in soup.find_all(_is_noteref):
        ref = _attr(anchor, "href").rpartition("#")[2]
        anchor.replace_with(noteref_marker(ref, anchor.get_text()))


def _resolve_href(path: str, href: str) -> tuple[str, str] | None:
    """A same- or cross-file ``href``'s target as (path, fragment); ``None`` if bare."""
    file_part, sep, fragment = href.partition("#")
    if not sep or not fragment:
        return None
    target_path = path if not file_part else str(PurePosixPath(path).parent / unquote(file_part))
    return target_path, fragment


def _effective_id(anchor: Tag) -> str | None:
    """An anchor's own id, or one borrowed from an id-only sibling right before it.

    Project Gutenberg's ebookmaker splits a noteref/return-link's id and
    href across two adjacent ``<a>`` tags — an empty "bookmark" anchor
    carrying just the id, immediately followed by the actual link — rather
    than carrying both on one tag the way other conversions do (Yates,
    Coetzee). The bookmark always comes first.
    """
    if own := _attr(anchor, "id"):
        return own
    prev = anchor.find_previous_sibling("a")
    if prev is not None and _attr(prev, "id") and not _attr(prev, "href"):
        return _attr(prev, "id")
    return None


def _links_back(target: Tag, target_path: str, path: str, own_id: str) -> bool:
    """Whether ``target`` (or a link near it) points back at ``(path, own_id)``.

    ``target`` itself carries the id being linked to; the actual ``href``
    that should round-trip back to the caller can sit on ``target`` itself
    (a note number that *is* an ``<a>``), on a descendant ``<a>`` (a note
    body ``<div>`` whose own number is one of its children), or — Project
    Gutenberg's split-anchor convention — nowhere inside ``target`` at all,
    when ``target`` is itself only an empty id-only bookmark and its actual
    "return" link is a later sibling under the same parent. Only fall out
    to the parent's own children when ``target`` has nothing of its own to
    offer; a target with real descendant links is trusted on those alone.
    """
    candidates = target.find_all("a", href=True)
    if target.name == "a" and target.get("href"):
        candidates = [target, *candidates]
    if not candidates and target.parent is not None:
        candidates = target.parent.find_all("a", href=True)
    return any(_resolve_href(target_path, _attr(a, "href")) == (path, own_id) for a in candidates)


def _is_note_like(tag: Tag) -> bool:
    """Whether ``tag`` or a near ancestor carries a footnote/endnote CSS class.

    Used only to arbitrate a same-file pair, where there's no shared notes
    file to read the note/noteref split off of. Nearly every EPUB
    conversion that marks footnotes with plain anchor pairs instead of
    ``epub:type`` semantics still names the note's own wrapper with a class
    naming it as one (Harnack's Project Gutenberg edition wraps each in
    ``<blockquote class="footnote">`` — a few levels above the id-bearing
    anchor itself, hence checking ancestors, not just the tag itself.
    """
    node = tag
    for _ in range(4):
        if node is None or not isinstance(node, Tag):
            break
        if "note" in " ".join(node.get("class") or []).lower():
            return True
        node = node.parent
    return False


def _pull_href_footnotes(paths: list[str], soups: list[BeautifulSoup]) -> list[Footnote]:
    """Fallback for notes cross-linked by plain ``<a id=.. href=..>`` pairs, no semantics.

    Some conversions link a noteref to its note with nothing but a pair of
    ordinary anchors, each carrying the other's id in its own ``href`` — no
    ``epub:type``/``role`` markup, so ``_pull_footnotes`` finds nothing; the
    notes chapter itself is often ``<div>``-based rather than ``<p>``-based
    too, so ``pull_endnotes``'s bare-``<sup>``-plus-heading heuristic
    (matched by section and number) misses it as well. An anchor's "own id"
    for this purpose comes from :func:`_effective_id`, not just its own
    ``id`` attribute — Project Gutenberg's ebookmaker splits that id onto a
    separate sibling bookmark tag. Read reciprocity directly: an anchor
    with an (effective) id and an href is a genuine noteref/note pair only
    if the element its ``href`` resolves to *also* links back to this
    anchor's own id — an ordinary cross-reference (an index's page-number
    link, a "see also") never does, since only a footnote apparatus
    round-trips both ways in this markup style. Which side of a confirmed
    pair is "the note" (as opposed to "the noteref", left in running text)
    is read off which file the pair's two ends actually live in: a shared
    notes chapter is the target of every chapter's own pairs, so it
    accumulates far more pair-endpoints than any one body chapter does —
    no heading-text guess needed.
    """
    ids: dict[tuple[str, str], Tag] = {}
    for path, soup in zip(paths, soups, strict=True):
        for tag in soup.find_all(id=True):
            ids[(path, _attr(tag, "id"))] = tag

    by_effective_id: dict[tuple[str, str], Tag] = {}
    pairs: dict[frozenset, tuple[str, str, str, str]] = {}
    for path, soup in zip(paths, soups, strict=True):
        for anchor in soup.find_all("a", href=True):
            own_id = _effective_id(anchor)
            if own_id is None:
                continue
            by_effective_id[(path, own_id)] = anchor
            resolved = _resolve_href(path, _attr(anchor, "href"))
            if resolved is None:
                continue
            target_path, target_frag = resolved
            target = ids.get((target_path, target_frag))
            if target is None or not _links_back(target, target_path, path, own_id):
                continue
            key = frozenset({(path, own_id), (target_path, target_frag)})
            pairs[key] = (path, own_id, target_path, target_frag)

    if not pairs:
        return []

    touches = Counter(path for pair in pairs.values() for path in (pair[0], pair[2]))
    notes_path, _ = touches.most_common(1)[0]

    footnotes = []
    for path, own_id, target_path, target_frag in pairs.values():
        if target_path == notes_path and path != notes_path:
            note_id, note_path, ref_path, ref_id = target_frag, target_path, path, own_id
        elif path == notes_path and target_path != notes_path:
            note_id, note_path, ref_path, ref_id = own_id, path, target_path, target_frag
        else:
            # No shared notes file to arbitrate (same file on both ends —
            # some books, Harnack's Project Gutenberg edition among them,
            # keep each chapter's own notes local rather than centralised).
            # Fall back to which side's own CSS class actually says "note".
            target_tag = ids.get((target_path, target_frag))
            self_tag = by_effective_id.get((path, own_id))
            if target_tag is not None and _is_note_like(target_tag):
                note_id, note_path, ref_path, ref_id = target_frag, target_path, path, own_id
            elif self_tag is not None and _is_note_like(self_tag):
                note_id, note_path, ref_path, ref_id = own_id, path, target_path, target_frag
            else:
                continue
        note = ids[(note_path, note_id)]
        container = note if note.name in _BLOCK_TAGS else note.find_parent(_BLOCK_TAGS)
        if container is None:
            continue
        for backlink in container.find_all("a", href=True):
            if _resolve_href(note_path, _attr(backlink, "href")) == (ref_path, ref_id):
                backlink.extract()
        footnotes.append(Footnote(ref=note_id, text=container.get_text(" ", strip=True)))
        container.extract()
        anchor = by_effective_id[(ref_path, ref_id)]
        anchor.replace_with(noteref_marker(note_id, anchor.get_text()))
    return footnotes


def _top_level_blocks(container: Tag, picture: Callable[[Tag], str]) -> list[tuple[Tag, str]]:
    """The document's own paragraph-level units: (owning tag, text) pairs, in order.

    Some conversions wrap every paragraph in its own ``<div class="...">``
    rather than a ``<p>``, with an outer wrapper ``<div>`` around the whole
    chapter body (seen in several Routledge/Taylor & Francis EPUBs — Yates'
    *Lull and Bruno*, *Ideas and Ideals*, Coetzee's *Stranger Shores*). A
    block tag can also — in malformed but real markup, e.g. an epigraph
    couplet in Couliano's *Eros and Magic* — own text of its own *and* nest
    a further block tag inside it (a heading directly wrapping a citation
    line, ended by a stray ``<p>``). Splitting only at block-tag boundaries
    (rather than picking either the outermost or the innermost block
    wholesale) handles both: a div-wrapped paragraph and a bare ``<p>``
    each become their own single unit; a block tag with mixed content
    contributes its own directly-owned text as one unit and each nested
    block tag as further units, in document order, rather than either
    merging everything into one blob (losing paragraph structure) or
    silently dropping the outer tag's own text (losing content).

    A drawn rule (``<hr>``) is a unit too, the only kind with no text. A
    picture is part of the text it sits in, as whatever ``picture`` returns.
    A table is read across, one unit per row.
    """
    units: list[tuple[Tag, str]] = []
    buffer: list[str] = []

    def flush(owner: Tag) -> None:
        text = " ".join("".join(buffer).split())
        # Text owned by ``container`` itself — never a real paragraph tag,
        # only the placeholder scope for content encountered before the
        # first block tag anywhere in the document (an XML declaration, a
        # leaked <title>) — isn't a paragraph unit; it also can't safely be
        # attributed a real owner, since it sits outside every block tag.
        if text and owner is not container:
            units.append((owner, text))
        buffer.clear()

    def walk(node: Tag, owner: Tag) -> None:
        # A non-block tag (span, html, body, an unrecognised wrapper...) is
        # descended into transparently, under the *same* owner/buffer, so a
        # block tag nested arbitrarily deep inside one is still found rather
        # than the whole wrapper being flattened by one get_text() call —
        # the bug an earlier version of this function had, which merged an
        # entire chapter's headings and paragraphs into a single unit
        # whenever they sat under so much as a bare ``<body>``.
        for child in node.children:
            if isinstance(child, Comment):
                continue
            if isinstance(child, Tag):
                if _WRAPPER_CLASS in (child.get("class") or []):
                    continue
                if child.name in _BLOCK_TAGS:
                    flush(owner)
                    walk(child, child)
                    flush(child)
                elif child.name == "hr":
                    flush(owner)
                    units.append((child, ""))
                elif child.name == "br":
                    buffer.append(" ")
                elif child.name in _RAISED and _is_numeric(child):
                    buffer.append(child.get_text(strip=True).translate(_RAISED[child.name]))
                elif child.name in _PICTURE_TAGS:
                    marker = picture(child)
                    if owner is not container:
                        buffer.append(marker)
                    elif marker:
                        units.append((child, marker))
                else:
                    if child.name in ("td", "th"):
                        buffer.append(" ")
                    walk(child, owner)
            else:
                buffer.append(str(child))

    walk(container, container)
    flush(container)
    return units


def _is_numeric(raised: Tag) -> bool:
    """Whether a ``<sup>`` or ``<sub>`` holds only figures, and isn't a link to a note."""
    text = raised.get_text(strip=True)
    linked = raised.find("a") or raised.find_parent("a")
    return (
        any(c.isdigit() for c in text)
        and not linked
        and all(ord(c) in _RAISED["sup"] for c in text)
    )


def _blocks_text(blocks: list[tuple[Tag, str]]) -> str:
    return "\n\n".join(text for _, text in blocks)


def _find_leaf_block(
    blocks: list[tuple[Tag, str]], fragment: str, soup: BeautifulSoup
) -> int | None:
    """The index of the top-level block a leaf's fragment id resolves to.

    Resolves the id to its nearest enclosing block tag, then picks the
    first unit whose owner is that tag or comes after it in document order
    — rather than a pure containment check, which breaks when the id's own
    block produced no unit at all: a bookmark anchor plus a full-page
    illustration and nothing else (real markup, in one Yates EPUB's
    chapter-opener pages) is an empty paragraph, so no owner is ever equal
    to or a descendant of it, even though the fragment is completely valid
    and the next block over — the actual chapter title — is exactly the
    right split point. Document order is read off ``soup.find_all`` over
    every block tag, wrapper and leaf alike, since a walk that assigns each
    block-tag element to a unit only when it's non-empty preserves that
    same relative order among the ones that do.
    """
    target = soup.find(id=fragment)
    if target is None:
        return None
    holder = target if target.name in _BLOCK_TAGS else target.find_parent(_BLOCK_TAGS)
    if holder is None:
        return None
    order = {id(tag): i for i, tag in enumerate(soup.find_all(_UNIT_TAGS))}
    holder_order = order[id(holder)]
    for i, (owner, _) in enumerate(blocks):
        if order[id(owner)] >= holder_order:
            return i
    return len(blocks)  # the leaf is there, but nothing under it is read


def _split_sections(
    paths: list[str],
    soups: list[BeautifulSoup],
    leaves: list[tuple[str, str, str | None]],
    footnotes: list[Footnote],
    marks: _Marks,
) -> list[Section]:
    """Divide a book's chapter files into sections along its own navigation tree.

    A file with no leaf pointing to it is front matter (before the first
    leaf), back matter (after the last), or — the common case, since
    Calibre splits a long chapter across several physical files but the nav
    only ever points at the first — a continuation folded into whichever
    leaf precedes it, rather than an unnamed section of its own. Bibliography
    entries pulled from a file attach to the leaf whose fragment matches the
    heading's own id, or to that file's own (usually sole) leaf when the
    heading has none. Footnotes attach to whichever section's own text
    actually carries their ``[^ref]`` marker, since one notes-chapter's
    entries (the endnotes fallback) land across several leaf sections, keyed
    by which chapter's body the marker itself ended up in — not by which
    leaf the note text was pulled from. Breaks and pictures are entered in
    ``marks`` as they are met, and attach the same way.
    """
    by_path: dict[str, list[tuple[int, str | None]]] = {}
    for index, (_, path, fragment) in enumerate(leaves):
        by_path.setdefault(path, []).append((index, fragment))

    texts: list[list[str]] = [[] for _ in leaves]
    bibliographies: list[list[BibliographyEntry]] = [[] for _ in leaves]
    front_matter: list[str] = []
    back_matter: list[str] = []
    current = -1

    for path, soup in zip(paths, soups, strict=True):
        entries, heading_id = _pull_bibliography(soup)
        blocks = marks.blocks(path, soup)
        own_leaves = by_path.get(path)

        if own_leaves is None:
            # A chapter split across several files (Calibre's own doing) only
            # has its first file as a nav leaf; the rest carry no leaf of
            # their own and continue whichever chapter is still open, not
            # "back matter" — that label is reserved for content past the
            # book's very last leaf.
            text = _blocks_text(blocks)
            if current == -1:
                bucket = front_matter
            elif current == len(leaves) - 1:
                bucket = back_matter
            else:
                bucket = texts[current]
            if text:
                bucket.append(text)
            if entries:
                bucket.extend(entry.text for entry in entries)
            continue

        bounds = sorted(
            (0 if fragment is None else (_find_leaf_block(blocks, fragment, soup) or 0), index)
            for index, fragment in own_leaves
        )
        if bounds[0][0] > 0:
            lead = _blocks_text(blocks[: bounds[0][0]])
            if lead:
                (texts[current] if current >= 0 else front_matter).append(lead)
        for i, (start, index) in enumerate(bounds):
            end = bounds[i + 1][0] if i + 1 < len(bounds) else len(blocks)
            text = _blocks_text(blocks[start:end])
            if text:
                texts[index].append(text)
            current = index
        if entries:
            target = next((i for i, f in own_leaves if f == heading_id), own_leaves[0][0])
            bibliographies[target].extend(entries)

    def assemble(
        title: str,
        parts: list[str],
        notes: list[Footnote],
        bibliography: list[BibliographyEntry],
    ) -> None:
        body = "\n\n".join(parts)
        marked: list[Marked] = [entry for entry in (*notes, *marks.found) if entry.marker in body]
        # A rule or a picture on its own, such as the cover, is not a section.
        if put_back(body, marks.found) or bibliography:
            sections.append(
                Section(title=title, text=body, marked=marked, bibliography=bibliography)
            )

    sections: list[Section] = []
    # Notes anchored in the front or back matter are not attached to it.
    assemble("Front matter", front_matter, [], [])
    for (title, _, _), text, bibliography in zip(leaves, texts, bibliographies, strict=True):
        assemble(title, text, footnotes, bibliography)
    assemble("Back matter", back_matter, [], [])
    return sections
