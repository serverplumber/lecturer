# Lecturer

Text-to-voice pipeline turning monographs into audiobooks that sound like
the author lecturing from his own book. Runs end to end today: extraction
(EPUB, PDF) → redaction (ordered layers producing manner-tagged utterances)
→ recitation (Kokoro-82M via kokoro-onnx) → publish (per-section `.m4a`, M3U,
chaptered `.m4b`).

The apparatus is the whole problem. Footnotes are woven into the spoken
text as digressions, citation sigla are dictated rather than read as
written, and the bibliography is parsed into structure only where the
document's own house style has been confirmed. Three weaving variants fork
the output tree: `book`, `glossed`, `verbatim`.

Standing constraint on the LLM's role, which most decisions below follow
from: it does work whose output can be checked, and nothing else. Its asks
are narrowed until they're verifiable (expand a confirmed author-siglum
pair, don't guess authorship); its results become hand-editable TOML
artefacts that deterministic code consumes, never runtime behaviour;
generated prose is guarded by a verbatim faithfulness check with a
deterministic fallback; and genuine ambiguity abstains and reports where to
look rather than resolving. When a change here would let the model decide
something unverifiable, that's the thing to push back on.

## Layout

- `lecturer/` — the cement-based CLI, split one file per verb (originally
  one 1113-line `lecturer.py`; broken up for launch since one file
  everybody touches for any command makes collaboration difficult, even
  though it was simple enough to manage solo). Mirrors the
  base.py-plus-feature-files-plus-`__init__.py` convention `extraction/`,
  `redaction/`, and `recitation/` already use: `workdir.py` (work-dir setup
  and naming — `prepare_workdir`, `slugify`, `section_stem`, the
  document/work-dir identity guard `_reconcile`), `io.py` (the
  `redactions/<variant>/` file-tree read/write format shared by every phase
  — `write_sections`, `write_redactions`, `write_review`,
  `read_redactions`), `phases.py` (the four pipeline phases —
  `_extract_phase`, `_redact_phase`, `_recite_phase`, `_publish_phase` —
  plus verb-shared glue like `_ensure_redactions`, `_provider`,
  `_elocution_dir`; used by more than one controller, which is why they
  live apart from any single verb's file), `arguments.py` (CLI argument
  tuples shared across more than one verb's `Meta.arguments`),
  `controllers/` (one cement `Controller` per verb: `base`, `extract`,
  `redact`, `estimate`, `recite`, `publish`, `lexicon`, and `classical` for
  both `draft-classical`/`promote-classical` together, since they're two
  ends of the same tier-1/tier-2 relationship), and `main.py` (the `App`
  class and `main()`). No behaviour changed in the split — every function
  kept its body, only import lines and file boundaries moved.

- `kinds/` — what each kind of text does differently, behind one interface;
  the verbs call it and never branch on the kind. `base.py` holds the
  interface: a `TextType` (its variants, which sections go unspoken, the
  published comment tag) sets up a `Job` for one variant of one book, and
  the job says what it would cost before it does anything billed.
  `monograph.py`: the redactional layers and their order, how `book`,
  `glossed` and `verbatim` treat footnotes, and what goes into `review.md`.
  `fiction.py`: `book` is one narrator and no model; `glossed` adds who
  speaks each line and how (see `redaction/dialogue/`). Scene breaks
  become long pauses, notes are read in place, and pictures are spoken from
  `figures.toml` (see `lecturer/figures.py` below). It leaves out
  `SeamMender` and `Elocutor`, which damage dialogue; the rest is planned in
  `docs/planned/fiction.md`.
  `extract --type fiction` records the kind in the work dir's `type.toml`;
  without that file it is a monograph. Asking a kind for something it
  doesn't do raises `KindError`. Kinds never import each other; what they
  share stays in the packages below.

- `extraction/` — strategy-pattern extractors (epub, pdf) producing
  `Section`s of running text with markers, and a table (`Section.marked`)
  of what they point to: `[^ref]` for a `Footnote`, `[break b1]` for a
  `SceneBreak`, `[figure 1a2b3c4d]` for a `Figure` (named by its contents,
  so one entry serves every appearance; EPUB only so far). Every book is
  marked the same way whatever its kind; a kind
  with no use for an entry asks for it back as printed
  (`Extraction.putting_back`), as monographs do with breaks and
  figures. Printed
  ornaments and `<hr>` rules count as breaks, and in an EPUB so does a gap
  followed by an unindented paragraph, read from the book's stylesheet
  (`gaps.py`, which also says what it is known to miss; expect to extend it
  book by book, as with citations). A break right beside a picture is the
  picture's frame and is dropped. In EPUBs, raised and lowered figures stay
  so ("3²"), a table is one paragraph per row, a Part's heading opens the
  first section under it, and Project Gutenberg's own notices are left out.
  `pdf.py`'s
  `ref` is `p{page}-n{number}` — `page` reads the PDF's own embedded page
  label (`Page.get_label()`, from its `/PageLabels`, falling back to a raw
  sequential count only when the PDF has none) rather than that raw count
  directly, so it names the page a reader would actually see printed rather
  than the page's raw position in the file. Those two only coincide when
  nothing precedes a book's own page 1 — every real PDF in this corpus
  front-loads a cover plus several roman-numeral pages first, which a raw
  count silently folds into the total, overstating every ref's page by
  exactly that many. Found (not designed for) via `citation_pairing.py`'s
  `Citation.ref`, verified by hand against `temple_gates`: the ref said
  page 83, the PDF's own page label and the page's own printed folio (both)
  said 70, the book's `/PageLabels` confirms a "Cover" page plus twelve
  roman-numeral pages (13 total) before arabic pagination restarts at page
  1 — 83 − 13 = 70 exactly. This isn't just an off-by-N annoyance: this
  book's own note numbering restarts each chapter, so a wrong page sent a
  human hand-verifying a locator to a _different, real_ note carrying the
  same number in a later chapter — wrong page, coincidentally real note
  number there too, not an obviously-broken result. Re-verified after the
  fix: same 759-footnote count, no `_pairing_holds` warning, and a second
  real PDF with no embedded page labels at all
  (`yates_1966_art_of_memory.pdf`) still extracts 542 footnotes identically
  to before, confirming the fallback preserves old behaviour exactly when a
  PDF has nothing better to offer. A section whose title reads as a
  bibliography gets a second pass in `pdf.py`: pymupdf's own block detector
  glues a hanging-indent reference list into one blob when consecutive
  entries don't leave it enough vertical gap to split on (entries run
  straight into each other with no separating space at all), so entries are
  instead recovered from each line's left-margin position — a
  `BibliographyEntry` per reference, the margin fixed per _page_ rather
  than once for the whole section, since this corpus mirrors margins
  between facing pages. Segmentation only, verbatim down to any same-author
  continuation dash ("———.") the typesetting used in place of repeating a
  name — parsing what an entry _means_ (author, primary vs. secondary
  source, the sigla it should resolve) is redaction's job, not
  extraction's. `epub.py` needs no such geometry hack: an EPUB's own `<p>`
  markup already bounds each entry, so its bibliography pass just finds the
  heading (guarded by a title-length check, since some conversions mistag a
  long body paragraph that merely contains the word "references" as a
  heading element) and takes the `<p>`/`<li>` siblings after it, merging
  one that doesn't end in terminal punctuation into the previous entry — a
  source line-wrap the conversion turned into a paragraph break, the same
  call `SeamMender` makes for prose torn by a page break. Footnote anchors
  become `[^ref]` markers through `base.py`'s `noteref_marker`, at all
  three replacement sites (`epub.py`'s two, `endnotes.py`'s bare-`<sup>`
  one): some markup keeps the word space _inside_ the anchor
  (`Bogomils<sup>37 </sup>into`), and replacing the anchor wholesale glued
  the words (`Bogomils[^n37]into`). That whitespace is re-emitted after the
  marker, never before, since redaction's `ANCHOR` swallows whitespace in
  front of a marker. Found through the glossator, not by reading output:
  `_faithful` strips anchors from the source, got `Bogomilsinto`, and
  rejected the model's correct `Bogomils into` — 19 of `eros_magic`'s 77
  rejects. Verified across all 9 corpus EPUBs: identical footnote counts,
  only spaces after markers changed, only `eros_magic` affected (31 glued
  anchors to 6, the 6 glued in the book itself before a dash or bracket).
  Chapter splitting reads the book's own navigation tree (`_nav_leaves`)
  rather than the spine alone: the spine only gives file order, and this
  corpus's EPUBs nest three navPoints deep (Part > numbered chapter), so
  only leaf navPoints become sections — a Part-level entry would otherwise
  swallow every chapter under it into one section spanning several. Read
  from the NCX the spine's `toc` attribute names; an EPUB3 nav document
  isn't parsed yet, since neither validated EPUB (both Calibre/EPUB2
  productions) declares one. A leaf's fragment can land mid-file — one
  Couliano EPUB packs three chapters and its bibliography into a single
  physical file, fragment-addressed — so a file's own top-level blocks are
  cut at whichever block carries that fragment's id, not just at file
  boundaries. A file with no leaf of its own (a chapter Calibre split
  across several physical files, the nav pointing only at the first)
  continues whichever section is still open rather than becoming spurious
  back matter; only content past the very last leaf earns that label — the
  earlier version of this routed _any_ untargeted file to back matter once
  one leaf had been seen, silently moving a third of some chapters' own
  footnote-bearing text there. Verified against Couliano's _Eros and Magic_
  and _I miti dei dualismi occidentali_: each section's own footnote
  markers summed to the same book-wide total `pull_endnotes` finds (492 of
  493 — the one gap is a pre-existing unpaired note predating this change,
  not investigated further), and dropping `linear="no"` spine items (a
  redundant cover page, and the interactive nav document itself — its own
  `<li>` list would otherwise read as body paragraphs) keeps two
  near-duplicate blobs out of the running text. Front matter still
  legitimately speaks a "Table of Contents" heading and the chapter list
  beneath it — a real printed Contents page from the book's own front
  matter file, not a nav artefact, so left as verbatim extraction requires;
  only redaction gets to judge whether it's worth reciting. Surfaced but
  left alone: `BIBLIOGRAPHY_TITLE`'s English-only regex means a non-English
  heading like "Riferimenti bibliografici" still gets its own correct
  section but never gets parsed into `BibliographyEntry` structure — no
  non-English book is actually in flight yet.

  **Parked: a structureless-PDF front end.** A scanned book with no real
  text layer, no outline, no font-size profile has no extractor path yet.
  Evaluated against a shortlist of upstream layout/OCR tools (pdf-craft,
  Marker, MinerU, olmOCR) looking for one that could turn such a blob into
  something with a TOC, front/back matter, and footnotes — i.e. something
  structured enough to hand to `epub.py`, reusing its nav-based chapter
  splitting above rather than reimplementing structure recovery per tool.
  One firm disqualification and one real candidate came out of it, but no
  forcing case to wire either in yet. **MinerU** strips footnotes outright
  ("removes headers, footers, footnotes... to ensure semantic coherence") —
  ruled out regardless of anything else, since footnote weaving is this
  project's whole point. **Marker** is Apache-2.0 for its code (a shortlist
  that had it down as GPL-3.0 was wrong) and is the only candidate that
  reuses an existing PDF text layer rather than always OCRing
  (`disable_ocr`), which matters since every real PDF in this corpus
  already has one. **pdf-craft** outputs EPUB with an auto-generated TOC —
  exactly the shape that would feed `epub.py` — but always runs
  DeepSeek-OCR even over a PDF with a perfect text layer, making it a poor
  general front door and a fit only for an actual blob. **olmOCR** always
  runs a 7B vision model per page with no documented footnote handling — a
  last resort for genuinely degraded archival scans, not general use. None
  of this is wired in yet, but the corpus has since grown real forcing
  cases — Fritz Graf's _Magic in the Ancient World_ and Yates'
  _Art of Memory_ and _Lull and Bruno_ are genuine blobs (`pdf.py`'s
  three-signal test — `doc.get_toc()` empty, `_font_profile`'s `note_size`
  coming back `None`, `_pairing_holds` failing — holds for all three).
  Kingsley's 2002 journal article "Empedocles for the New Millennium" is a
  near-miss on that same test — a real `note_size` (7.8pt) and, after
  fixing `_NOTE_START` to accept a bare space as well as a period, real
  note _text_ (163 parsed, up from 2) — but the in-body superscript digits
  carry the OCR's own character-substitution errors (`[` for `I`, `.` for
  `,`, seen throughout its footnotes too) often enough that only 37% of
  notes ever find their anchor, short of `_pairing_holds`'s 50% floor, so
  it still extracts with every footnote discarded. Michael Allen Williams'
  _Rethinking Gnosticism_ and the PDF duplicate of Couliano's
  _Eros and Magic_ are a narrower case: a real text layer, no OCR needed,
  but no embedded outline at all (only two of the three signals) — exactly
  Marker's fit, since `disable_ocr` reuses that text layer rather than
  discarding it. All of these are English, unlike the non-English blobs
  `BIBLIOGRAPHY_TITLE`'s regex and the other closed-vocabulary systems
  above were originally parked for — internationalization is no longer the
  blocker for this group; actually wiring Marker in is. The one file with
  no extractor at all — the `.djvu` of _Eros and Magic_ — still just
  duplicates a title already extracted from its EPUB.

- `redaction/` — redactional layers (`Redactor`s, applied in order)
  reworking the extraction into a `Script` of `Utterance`s tagged with a
  delivery `Manner`, ready for the TTS. Named for redaction criticism. The
  monograph's layers, in order (`kinds/monograph.py`): `SeamMender` (joins
  paragraphs torn by page breaks), a footnote weaver, `Elocutor` (speaks
  inline citation abbreviations aloud instead of leaving them for the TTS
  to mangle — "1 Cor 2:10" → "First Corinthians two, ten"; a list of
  `System`s in `redaction/elocution/`, one file per abbreviation scheme,
  each tried in turn — see below), `LanguageTagger` (splits utterances at
  writing-system boundaries and tags them, e.g. `lang=grc`; Latin-alphabet
  language switches are left for `TongueInterpreter`), optionally
  `TongueInterpreter` (`--interpret`: LLM-tags Latin-alphabet switches
  maximally — loanwords, Latin phrases, transliterated Greek, source-form
  names; cheap model by default, `tongue_cache.json` in the work dir), and
  `Cantillator` (points overlong comma-free stretches with breath commas at
  clause boundaries — unspoken, but the TTS breathes there instead of
  improvising a pause mid-phrase). The weaver is `NoteDropper` by default
  (read the book plain — anchors stripped, no note spoken), `Glossator`
  with `--llm` (one call per annotated paragraph, prefixed by a
  cache-stable context — the work dir's `synopsis.txt` (drafted once by the
  glossator's model, then hand-editable, never regenerated) plus the full
  current chapter under a cache breakpoint; substantive notes respoken as
  asides, bare citations dropped; write-through cache in
  `gloss_cache.json`, keyed by paragraph inputs only so context refinements
  never invalidate finished work), or `FootnoteWeaver` with
  `--verbatim-notes` (every note verbatim at its anchor — inspection mode).
  The glossator calls through `Provider` adapters in
  `redaction/providers.py` — `--provider anthropic` (default) or `openai`;
  local models run via the openai adapter with `--base-url` pointed at any
  OpenAI-compatible server (Ollama etc.; `--effort high` for gpt-oss). A
  faithfulness guard requires the returned body prose to reproduce the
  paragraph verbatim and in full, letter for letter with whitespace ignored
  entirely (a listener only hears word boundaries, and every reject traced
  to whitespace was the model repairing a space lost at a note anchor);
  guarded or failed paragraphs fall back to the verbatim weave.
  `AnthropicProvider` sends `thinking={"type": "adaptive"}` optimistically
  and, on the specific `BadRequestError` a model without adaptive-thinking
  support raises (Haiku 4.5 among them — the default for every cheap-tier
  call: `draft-lexicon`, `TongueInterpreter`, `draft-classical`), disables
  it and retries once, then stays off for that provider instance — found
  for real running `draft-classical` against `temple_gates`; a hardcoded
  model list was rejected in favour of this since it would only go stale as
  new models ship.

- `redaction/notation.py` finds written forms the voice misreads, such as
  exponents and primes, and `redact` enters them in `lexicon.json`. A form
  with one meaning gets a reading; one with several ("G²", a power or an
  edition) gets a `note` and no reading, which the lexicon ignores until
  someone fills it in. No model is involved.

- `redaction/dialogue/` finds who speaks each line of a story, and how.
  `pieces.py` cuts paragraphs where speech starts and stops, by the book's
  own quotation marks (by sentence if it has none), and numbers the pieces.
  `director.py` shows the model a scene at a time and gets back labels for
  the numbers, never words: the script is built from our own pieces, so
  there is no faithfulness check because there is nothing to check. Lines
  with no speaker, or one not in the cast, go to `review.md`. `cast.py`
  holds the cast, drafted once by `draft-cast` from the whole text and then
  hand-edited: `cast.toml` for a novel, `cast/*.toml` for a collection
  (`--stories`), each naming its `section`. Labels are cached per scene in
  `gloss_cache.json` without the cast in the key, so editing the cast is
  free; keep a renamed character's old id as an alias.

- **Citation dictation**, in `redaction/elocution/` — inline scholarly
  citations ("1 Cor 10:2–4", "Or. 32.9.6–10") are author's-own-prose, not
  apparatus, so they can't be dropped like bare footnotes; they need to be
  _spoken_, just not as written. Not folded into the lexicon (phoneme-level
  substitution, not word rewriting) and not folded into `Glossator` (whose
  faithfulness guard requires body text verbatim; `Elocutor` is the first
  layer allowed to rewrite the author's actual words). Plain regex
  throughout — a parser generator would buy grammar (nesting, precedence)
  these flat locators never need, and it can't fix cross-system siglum
  collisions either, since those are semantic, not structural. `base.py`
  holds the engine (`System`, `mechanical_locator`, `Elocutor`); one file
  per abbreviation scheme holds only its siglum table. Recognition splits
  in two: the numeric locator (siglum + multi-part number/range) is
  mechanical — spelled out, with book/chapter/section labels dropped
  ("6–10" → "six to ten"; a range dash may be a hyphen, en dash, or true
  minus sign — this corpus's typesetting uses U+2212) — labels come back
  only if a sample sounds wrong without them; the siglum's spoken form is
  each system's own vocabulary. `Elocutor` merges every system's sigla into
  **one combined regex pass**, not one sequential pass per system: a
  separate pass per system would let a later, narrower pattern's own scan
  claim a substring an earlier, wider citation should have owned whole
  (biblical's "2 Cor" vs a bare classical "Cor." would turn "2 Cor. 3.18"
  into "2 Coriolanus three, eighteen" under naive sequential passes). One
  merged, longest-siglum-first alternation lets the regex engine's own
  leftmost, non-overlapping scan settle that for free. Entries are never
  deduplicated by siglum text alone — two systems can legitimately share a
  written siglum with _different locator shapes_ (Plato's "Apol." in
  Stephanus page+letter vs. a patristic "Apol." in chapter.section), and
  since each is its own alternation branch with its own locator
  sub-pattern, the regex engine's own backtracking picks whichever one's
  full pattern actually matches the text that follows — no explicit
  disambiguation needed. Only a siglum that is identical _and_ shares a
  locator shape ("Num" for Numbers vs. Plutarch's _Numa_, both plain dotted
  numbers) is genuinely ambiguous; those tie-break by system priority —
  earlier systems in `default_systems()` win. A real "Num" citation for the
  losing system, in a corpus that cites both, is the one case this can't
  get right — that needs context, which is exactly the boundary the
  LLM-drafted systems below are meant to live behind, not cross.
  `bare_author_system` is the first system that isn't a siglum table: most
  classical authors never get their own multi-work abbreviation (SBL
  enumerates the ones that do — Josephus, Philo, Suetonius, ... — each
  because their body of distinct works needs disambiguating), so someone
  conventionally cited as having written one work is just named directly
  before the locator ("Cassius Dio, 57.25.8", "Livy, 1.36.2–6"). Reuses the
  same matching/replacement machinery, keyed by the author's own full name
  instead of an abbreviation — the "siglum" is the name, "spoken" is that
  name again with its comma baked in (the separator itself is consumed by
  the match, so the pause a reader would say has to be re-added; added
  unconditionally, even where the source has none). `_merge`'s separator
  between siglum and locator is `[,.]?` (was `\.?`) to admit this comma
  alongside the existing period-or-nothing convention — a single literal
  space, not `\s+`, since extraction joins paragraphs with blank lines and
  widening the whitespace too would let a siglum-shaped word ending one
  paragraph match across the break. Verified against `temple_gates`: diffed
  `Elocutor`'s full output over all 748 footnotes before and after, both
  with the separator widened alone (zero changes) and with a
  `bare_author_system(["Cassius Dio"])` added (22 lines changed, every one
  a genuine new Cassius Dio conversion, nothing else touched). Surfaced two
  narrow, pre-existing edge cases the generic locator was never exercised
  against before now: a trailing disambiguation letter ("57.18.5a" converts
  "57.18" and strands ".5a" — an excerpt fragment number from Cassius Dio's
  own critical edition, not Stephanus's fixed a-e page division; still
  open, and only one occurrence in this corpus so far, not yet worth
  building for. Unlike Stephanus's own letter, which is capitalised so a
  TTS reads it as a letter name rather than the indefinite article, a bare
  letter needs no such transliteration — Kokoro already pronounces it
  correctly as-is). The other edge case — `LOCATOR` capped at three
  dot/colon-separated numbers, stranding a fourth ("Livy, 13.16.8.1"
  converted "13.16.8" and left ".1") — is fixed: uncapped to one-or-more
  repetitions on both the main chain and the range side, since nothing
  about the grammar depends on a fixed depth and real citations in this
  corpus go to four parts. Re-verified against `temple_gates`: 3 more lines
  changed, every one a genuine fix, nothing else moved.
    - `bare_authors.py` — turned out _not_ to be purely document-local
      after all: whether Cassius Dio needs a work-siglum is a fact about
      how many works Cassius Dio wrote, not about any one book's own
      bibliography, so it's the same kind of closed fact
      `biblical.py`/`stephanus.py` hardcode once rather than re-derive per
      document. The trigger was Livy — cited bare five times in
      `temple_gates`' own footnotes, exactly like Cassius Dio, but with
      _no_ separate bibliography entry in this book at all, so
      `pair_sigla`'s bibliography-gated derivation could never confirm him
      no matter how many real citations existed. `BARE_AUTHORS` holds both
      names, each verified against a real citation rather than transcribed
      from any handbook, and feeds `default_systems()` via
      `bare_authors_system()` — universal, like every other closed system.
      `kinds/monograph.py`'s `_bare_author_systems` still runs
      `sniff_style` → `parse_bibliography` → `pair_sigla` per document, but
      now only as the supplementary layer for whatever a _specific_ book's
      own bibliography confirms beyond this closed list, excluding names
      already in `BARE_AUTHORS` so the two layers don't double up.
      Re-verified against `temple_gates` after the split: 10 more lines
      changed, every one a genuine new Livy conversion, Cassius Dio's
      untouched.
    - `biblical.py` — the SBL Handbook's book sigla: closed, universal,
      hardcoded, no draft
      needed.
    - `stephanus.py` — Plato's dialogues, cited by Henri Estienne's 1578
      page+letter pagination rather than any edition's own page numbers.
      Closed and standard like biblical, so also hardcoded, but its locator
      shape ("364b", "514a2", ranges like "364b–365a") is different enough
      from the dotted default that it supplies its own (`base.py`'s
      `STEPHANUS_LOCATOR`/`stephanus_locator`). Its "Apol." (Plato's
      _Apology_) is the reason the shape-based disambiguation above exists:
      the classical citations in this corpus already use "Apol." for a
      patristic Apology under the dotted locator, so the two need to
      coexist under the same siglum without either being dropped once
      classical's table grows to include it.
    - `classical.py` — the heterogeneous Latin author-work abbreviations
      ("Or." → "Oration", "Ann." → "Annals", ...). Open-vocabulary, so past
      its one hand-verified seed ("Num" for Plutarch's _Numa_, listed first
      in `default_systems()` so it wins the tie against biblical's Numbers)
      the real table is grown externally, in
      `redaction/elocution/canon.py`'s two tiers, rather than by further
      hand-editing this module: tier 1
      (`elocution_dir/classical_sigla.toml` — this machine's shared canon,
      valid for every book) and tier 2 (`<work dir>/classical_sigla.toml` —
      this one document's own entries). Both TOML, both for the same
      reason: an entry can carry a real comment recording _why_, the same
      provenance the closed tables keep inline, rather than splitting
      formats because tier 2 is also tooling-written — `promote-classical`
      (below) already proves `tomlkit` writes TOML programmatically,
      comments and all, so there was never a principled reason to keep tier
      2 on JSON once it needed to carry that kind of provenance too.
      Precedence is seed < tier 1 < tier 2; only `promote-classical` ever
      writes tier 1, additively, never touching a siglum it already has.
      `elocution_dir` is ordinary Cement config
      (`[lecturer] elocution_dir`, or `LECTURER_ELOCUTION_DIR`), defaulting
      to `~/.config/lecturer/elocution` so a real install needs no setup —
      see `docs/contributing.md` for the repo-local dev override that keeps
      a checkout's own canon from silently sharing state with an installed
      copy on the same machine.
    - `draft-classical`/`promote-classical`
      (`redaction/elocution/draft.py`, `canon.py`) — `draft-classical`
      seeds tier 2 by reusing `citation_pairing.py`'s `pair_sigla`:
      computed there already, but until now only its `siglum is None`
      (bare-author) rows were used, the `siglum is not None` rows are
      candidates here, excluding any siglum a system already resolves
      (covers Josephus/Philo's own dedicated tables for free, since their
      sigla are already in the merged set) and any siglum `pair_sigla`'s
      own `collisions()` flags ambiguous. The LLM's only job is expanding
      an already-confirmed author+siglum pair into a spoken title ("AJ" →
      "Jewish Antiquities") — narrower and safer than guessing authorship,
      exactly the boundary this file and `citation_pairing.py` were
      originally written to describe before either was built. A siglum that
      stays unresolved — genuinely ambiguous, or the model wasn't confident
      — isn't dropped: it's written into tier 2 as a **stub**, no `spoken`
      key (so `canon.py`'s loader ignores it exactly as if it weren't
      there) but a real TOML comment recording why, plus a `bibliography`
      hint pulled verbatim from this document's own confirmed
      primary-source entries naming the candidate author(s). A stub is the
      one thing a later, more confident run is allowed to overwrite without
      a human editing it first; two stubs never replace each other, so a
      hint stays stable rather than churning every run. `promote-classical`
      copies only `spoken` into tier 1 — a stub's own
      `note`/`candidates`/`bibliography` are this document's scratch
      context, not a fact about the siglum worth keeping once resolved.
      Verified end to end against a real re-extraction of `temple_gates`:
      27 real candidates, correctly withholding "Ann." (Tacitus 13x vs.
      Suetonius 1x — the same collision `citation_pairing.py`'s own bullet
      below already confirmed a genuine citation slip in the book, not a
      scanner bug). Left as an open stub in tier 2 regardless: a document's
      own earlier note concluding _which_ author is right is exactly the
      kind of judgement `draft-classical` and `promote-classical` are built
      to leave to a human rather than apply automatically — the stub's
      `locators` (`docs/classical-sigla.md`) are there so whoever makes
      that call can go verify it against the book itself first. Two
      separate real model runs resolved 25 then 2 more (additive, nothing
      overwritten); promoted into `classical_sigla.toml`, idempotent on a
      second promote; and `default_systems(elocution_dir=...)` actually
      speaking a promoted entry through `Elocutor` ("Suetonius, Ner. 49.2"
      → "Suetonius, Nero forty-nine, two"). Surfaced along the way, fixed,
      unrelated to this feature specifically: `AnthropicProvider.ask` sent
      `thinking={"type": "adaptive"}` unconditionally, and Haiku 4.5 — the
      default cheap tier every draft sweep here uses (`draft-lexicon`,
      `TongueInterpreter`, `draft-classical`) — rejects it outright; now an
      instance-level fallback (optimistic on the first call, retries once
      without thinking on that specific error, stays off after) rather than
      a model-name list that would only go stale. See
      `docs/classical-sigla.md` for the walkthrough.
    - `philo.py`, `josephus.py` — SBL §8.3.6/§8.3.7 tables, closed and
      hardcoded on the dotted locator. Philo deliberately omits bare
      "Leg.": this corpus cites three different works under it with the
      same locator shape, which shape-based disambiguation can't separate.
    - `diels_kranz.py` — the Presocratics' "DK 31 B112" (chapter, A/B,
      item); one siglum, its own locator shape (`base.py`'s
      `DIELS_KRANZ_LOCATOR`). Verified against 24 citations in Kingsley's
      _Ancient Philosophy, Mystery, and Magic_; the 3 that don't convert
      are listed in the module's TODO.
    - `pseudepigrapha.py` — SBL §8.3.4, typed in by hand rather than
      transcribed from SBL's compilation; the module docstring records the
      cleanup it needed (cross-reference entries resolved to their
      targets, parenthetical glosses dropped from the spoken form).
    - `qumran.py` — a `PatternSystem`, not a table: "4Q246" is read
      call-sign style, a named scroll ("1QH", "4QMMT") by name, copy
      letters spoken capitalised; the Damascus Document ("CD") is a plain
      `System` alongside it. Verified against 105 citations across Collins
      and deClaisse-Walford.
    - **Still to come**: Bekker numbering, a further closed system of the
      same shape as biblical/Stephanus, once it shows up outside
      footnotes. Units (SAE vs SI collisions) are parked until citation
      dictation's systems are mature enough to tell whether the same
      machinery generalises or the two need separate treatment.
    - `bibliography.py` — turns extraction's raw, geometry-segmented
      `BibliographyEntry` list into structure: `authors`, `role` (ed./eds.,
      an editor's names still belong in `authors`), `translator` (a
      "Pausanias, trans. X" entry's translator is not any kind of author of
      the work, so it gets its own field — `authors` is left empty rather
      than misattributed), `title`, `container` (journal siglum, or the
      book a chapter is _in_), `editors`, `year`, `pages` — one dataclass,
      one parser, one module, per `docs/elocution.md`'s Pass 0/1, rather
      than split across per-component files: no database or service
      boundary here justifies carving up one parsing job over one list of
      strings. `sniff_style` confirms (never assumes) the corpus's one
      validated house style — Chicago/SBL notes-bibliography, year at the
      entry's tail — before the parser runs at all; author-date's
      year-after-author, or anything else unconfirmed, abstains every entry
      to raw `text` rather than mis-parsing a shape this project has never
      tested against. Confirmation needs _coverage_, not just an absolute
      count: validated against a second real bibliography (Couliano's
      _Tree of Gnosis_, a different house style entirely), an early version
      of the gate misfired — 5 of 288 entries happened to parse as
      tail-year, clearing the absolute threshold while the other 283 went
      unmeasured and unrecognized. Fixed by requiring the tail-year signal
      to cover a real fraction of the whole entry list (`_MIN_COVERAGE`),
      which separates the two corpora (63.9% vs. 1.7%) where the ratio
      among only the entries that parsed couldn't (~99% for both). The
      same-author continuation marker is also fully sniffed, never
      hardcoded: three real corpora have shown three different markers
      (temple_gates' typeset em dash "———.", _Tree of Gnosis_'s double
      hyphen "--,", Couliano's _Eros and Magic_'s single hyphen "-.") —
      both the character and the run length are read off the document, not
      assumed to be an em dash repeated three times. Every field is
      best-effort and `text` is always kept verbatim regardless.
      `classify_sources` classifies each parsed entry primary (ancient) vs.
      secondary (modern) — HEU feature scoring, not identity resolution,
      from structural signals verified against real bibliographies rather
      than assumed: a non-empty `translator` (fronts a modern name but
      presents someone else's work as a translation — `authors` is already
      empty for these) is strong enough alone. A bare/natural-order first
      author (no comma — "Cassius Dio" rather than a modern scholar's
      "Surname, First") is **not** strong enough alone, even though it
      looked that way against the first validated corpus: a second real one
      (Couliano's _Eros and Magic_) turned up "Faust. Cahiers de
      l'Hermétisme..." and "Soleil. Le Soleil à la Renaissance...", where
      the bare capitalized word is the print bibliography's own filing
      keyword for an anonymous themed collection, not a person. It now
      needs corroboration from a modern edition apparatus — a known
      ancient-text series (`LCL`, `Loeb Classical Library`,
      `Ancient Christian Writers`) or a "Translated by"/"Edited by" credit
      anywhere in the entry's own text (checked as raw text, since those
      fields are only structurally populated for specific entry shapes and
      "Translated by Earnest Cary" sits mid-entry in a plain "Author.
      Title." bare-name entry) — every genuine bare-name entry in both
      validated corpora carries one or the other, since an ancient text
      only reaches a modern bibliography through a modern edition or
      translation. The apparatus signal alone still isn't enough, precisely
      because of the original counterexample (a modern "Introduction" essay
      published _inside_ a Loeb-adjacent volume, correctly left secondary).
      This is the foundation `draft-classical`'s LLM sweep reads from, via
      `citation_pairing.py`'s `pair_sigla` below.
    - `citation_pairing.py` — a document's own author-siglum vocabulary,
      read off its footnotes rather than aligned from bibliography titles.
      `docs/elocution.md`'s `truncation_aligner` (component 6) assumed a
      bibliography entry's title text could be aligned against a footnote's
      abbreviation; this corpus's primary sources are collected Loeb-style
      entries with no per-work title to align against, so that never had
      anything to work from. What works instead: a citation already names
      its author in full right next to the siglum ("Josephus, AJ 18.81–84",
      "Tacitus, Ann. 2.32") — `pair_sigla` counts every (author, siglum)
      pairing the footnotes' own text supplies, gated on
      `bibliography.py`'s confirmed `is_primary_source` authors so no name
      is ever guessed, only read, and keeps a capped sample (three) of
      `Citation`s (footnote `ref` + the citation's own locator) per pairing
      — not for identity, already settled, but so a human checking a
      `draft-classical` stub can go find the actual occurrence rather than
      trust a bare count. `ref` alone is already a direct grep target
      against `sections/*.footnotes.txt` in this corpus, which numbers
      footnotes by page (`[^p70-n105]`) rather than restarting per chapter.
      An author cited with no siglum at all ("Livy, 1.36.2–6") is itself a
      real result — one work, nothing to abbreviate. `collisions` flags a
      siglum paired with more than one author in this document rather than
      silently keeping whichever it saw last; verified against
      `temple_gates`, the one collision it caught ("Ann." — Tacitus and
      Suetonius) turned out to be a genuine citation slip in the book
      itself, not a scanner bug — still left for a human, not resolved here
      or by `draft-classical` below, since which of the two is right is
      exactly the judgement call `collisions()` exists to hand off rather
      than guess. Wired up by `draft-classical` (above): every other
      pairing here — one where `pair_sigla` paired exactly one author with
      a siglum — is a candidate for turning that siglum into a spoken
      expansion ("AJ" → "Jewish Antiquities"), a narrower, lower-risk LLM
      ask than guessing authorship, since the author side is already
      settled here.
    - **Citation review** — every abstain-over-guess layer above still
      needs a way to tell a human "look here," not just silently leave text
      unconverted. `Elocutor` now scans its own input (both utterance text
      and, for the `book` variant, notes `NoteDropper` left on
      `section.footnotes` rather than folding into utterances — the only
      weaver that leaves citations Elocutor's substitution pass never
      touches) for a known siglum sitting next to something locator-ish — a
      digit immediately glued on, or a couple of separator characters away
      — that the strict merged pattern didn't accept. Not a diagnosis: it
      reports _where_, with enough surrounding context to read _why_ off
      the text, not a guess at which of several possible causes (missing
      space, OCR noise, an uncovered locator shape, a genuine siglum
      collision) applies — the same posture as every abstain above.
      `PatternSystem` (Qumran) is skipped: a generative shape has no fixed
      siglum to scan for in the first place. `lecturer/io.py`'s
      `write_review` writes the result to `redactions/<variant>/review.md`
      — `.md`, not `.txt`, so `read_redactions`'s glob never mistakes it
      for a section — overwritten by every completed run, even to "nothing
      to review", and only by those, so it always describes the scripts
      beside it.
      Verified against two real corpora: Kingsley's
      _Ancient Philosophy, Mystery, and Magic_ (a blob PDF, so its
      Diels-Kranz citations sit in running body text rather than footnotes)
      surfaced 27 spans in a report short enough to read end to end,
      including the 3 already known from `diels_kranz.py`'s own TODO
      ("DK47A1" with no space, "DK 21 Bag" and "DK 87 B6o" from OCR
      digit/letter confusion) — plus a genuinely new pattern, "DK 1.
      289.17" and the like: Diels' own volume/page citation shape, distinct
      from the chapter/letter/item fragment grammar `diels_kranz.py`
      implements, evidenced but not yet worth building a system for on one
      corpus alone. `temple_gates` surfaced 21 spans, all one shape:
      Justin's/Apuleius's/Tertullian's "Apol." and Philo's/Cicero's "Leg."
      in chapter.section form, losing to Stephanus's identically-spelled
      "Apol."/"Leg." (Plato's *Apology*/*Laws*, page+letter form) under
      `_merge`'s priority tie-break — confirming component 9
      `patristic_sigla`'s gap (`docs/elocution.md`) is a real, evidenced
      collision in this corpus, not just the hypothetical the
      shape-disambiguation design doc-comment above uses as its example.
      Checked for the live-mispronunciation risk this implies (a
      `Leg.`/`Apol.` locator that _does_ happen to fit Stephanus's
      page+letter shape would be silently spoken as Plato, invisible to a
      review that only reports what the pattern rejected): none found in
      `temple_gates`'s redacted output. Separately, `extraction/pdf.py`'s
      `_pairing_holds` bail — silently discarding every parsed footnote on
      an OCR/anchor mismatch — now `warnings.warn`s instead of failing
      silent, the one bail site destructive enough (whole-document footnote
      loss) to warrant a warning ahead of citation review's own
      per-document report.
    - **Reverted-paragraph review** — the same `review.md` gained a second,
      independent section for a gap on the glossing side: a paragraph whose
      model response either wasn't usable or failed `_faithful` falls back
      to the deterministic verbatim weave (`weave_utterance`) silently —
      and isn't written to `gloss_cache.json`, so a later `redact --llm`
      run retries (and re-bills) it every time, forever, with no record of
      the earlier attempt. Surfaced concretely glossing `eros_magic` for
      real under `claude-opus-4-8`: `estimate-gloss` kept reporting a
      nonzero "remaining" count after a complete run (33 of 295 paragraphs,
      ~11%) with no way to tell which ones or why. `Glossator._ask` now
      returns `(pieces, reason)` instead of just `pieces` — `reason` names
      which of the two failure modes happened ("no usable response from the
      model" vs. "the model's own body text didn't reproduce the paragraph
      verbatim") — and `_gloss_utterance` records a `RevertedParagraph`
      (section, footnote refs, reason, a text snippet) instead of just
      falling back silently. Deliberately a reporting fix only, not a
      caching-behaviour change: caching the fallback would permanently
      foreclose a later run's chance for the model to succeed on retry,
      which is exactly the property that makes the 33-remaining count
      _honest_ in the first place (`estimate-gloss` already correctly
      predicts a retry will re-bill these). `kinds/monograph.py`'s
      `_review` takes both `near_misses` and `reverted` and renders them as
      two `##` sections in one file rather than two files, since both are
      the same "look here" posture. Written on success only: a
      crashed run writes no scripts, so its review would describe ones that
      don't exist and replace the one that matches those on disk. Verified with a
      synthetic provider exercising both failure modes plus a genuinely
      faithful success in the same run: exactly the two failures land in
      `reverted` with the right reasons, the successful paragraph is cached
      and does not appear. The rejected response itself is now kept too, in
      the work dir's `gloss_rejects.json` (keyed like `gloss_cache.json`;
      the paragraph, its notes, and every rejected attempt's pieces) —
      written through by `Glossator._keep_reject`, never read back as a
      cache, so retry-on-next-run is unchanged. Previously discarded
      outright, which lost 77 billed responses on `eros_magic`; 19 of those
      paragraphs held a glued anchor (`Bogomils[^n37]into`) that
      `_faithful`'s anchor-stripped source turned into `Bogomilsinto`, so
      the model's correct `Bogomils into` failed — an extraction bug, not
      the model (3 more are glued in the book itself, before a dash or
      bracket, so their cause is still unknown). Only a faithfulness reject
      has output to keep; an unusable response has none. When the check
      later grows more tolerant, `Glossator._lookup` replays a kept reject
      before calling: the first attempt `_faithful` now accepts is cached
      and the entry leaves the rejects file, with no call made. The replay
      happens in memory and is written out only by the glossing path, so
      `estimate-gloss` (whose own `Glossator` must be given `rejects_path`
      too — missing at first, which made it price two paragraphs `redact`
      then recovered for free) excludes recovered paragraphs without
      writing anything. Verified on `ideas_and_ideals`: its 2 remaining
      rejects (`Johnson[^…]is`, `1619.[^…]Andreae’s`, unspaced in the
      EPUB's own markup) were recovered by `redact --llm` with no billed
      call, and `estimate-gloss` then reported nothing left; the estimator
      fix was verified synthetically, since that real state was used up.

- `recitation/` — speaks the script (the `recite` verb): `Reciter` strategy
  protocol, one WAV per section into the work dir's `audio/`.
  `KokoroReciter` runs Kokoro-82M via kokoro-onnx (pure wheels, CPU ~4×
  realtime; model fetched once into `~/.cache/lecturer`). Text is chunked
  at sentence boundaries under Kokoro's 510-phoneme batch limit
  (mid-sentence splices sound like random commas). Apparatus sections
  (front matter, bibliography, index, ...) are skipped by default —
  `--sections REGEX` chooses explicitly — and existing WAVs are kept, so
  re-runs only synthesise what's missing. `publish` binds the recited
  sections into an `.m4a` each, an `.m3u` playlist of those, and a single
  chaptered `.m4b` audiobook per variant (AirDrop it to a phone and Books
  treats it right). It needs ffmpeg. The `.m4a` files serve players that can't
  open an `.m4b` or find its chapters, some of those made for blind listeners
  among them, and the `.m4b` is those same files joined without encoding: 14
  hours take 15 minutes to encode on one core and half a minute to join, so
  adding a chapter must never mean the former. Chapter marks count by the
  WAVs' lengths; an `.m4a`'s includes 1024 samples of encoder lead-in that
  joining drops. The `.m4b` is joined again when a WAV is newer or its chapters
  aren't the ones wanted. All carry real
  tags — title, artist, album, date, genre — read from `metadata.toml` in
  the work dir (`lecturer/metadata.py`), which `extract` drafts from the
  document and nothing rewrites, since it is then the user's to correct;
  `publish` drafts it for a book extracted before it existed. `album_artist`
  credits what made the audiobook: Lecturer, the glossing models in
  `gloss_usage.jsonl` (glossed scripts only) and the voice's model. The
  document's own metadata comes from `extraction.read_metadata` (an EPUB's OPF
  `<metadata>` block, filtering `dc:creator` to `opf:role="aut"` so a
  translator credit doesn't end up as a co-author; a PDF's trailer Info
  dictionary, trusting `creationDate` for the year since a born-digital PDF
  stamps that close to publication — unlike an EPUB's separate
  Calibre-conversion timestamp, which is why that one reads `dc:date`
  instead). Every field is left `None` rather than guessed when the
  document doesn't state it plainly, the same abstain-over-guess posture as
  `sniff_style`. One field is spent on the software itself: every file's
  `comment` tag credits Lecturer with a link back to the repo, followed by
  whatever `metadata.toml` has under `comment` — the one
  part of "fill in every field" that isn't a fact about someone else's
  book. The book's cover goes in
  too: `extract` saves an EPUB's own as `cover.jpg` or `.png` in the work
  dir, the user may add a better one as `cover.` anything (ffmpeg converts what
  isn't a JPEG or PNG), and a PDF has none unless they do. `recitation/tags.py` writes both with mutagen, into a copy that
  then replaces the file. `publish` compares what each file holds with what
  it should, so a changed tag or cover never means encoding again. Chapter titles are escaped (`\`, `=`,
  `;`, `#`, newline) on their way into ffmpeg's `FFMETADATA1` file. `--voice`
  takes a name or a weighted blend of style vectors (default
  `af_kore+af_aoede`; af_heart/af_bella glottal-pause before vowel-initial
  words — measure, don't trust ears alone). Tagged languages Kokoro was
  trained on switch to a native voice; Latin (Italian rules —
  ecclesiastical) and Greek (Modern Greek values — Reuchlinian;
  transliterations via Italian) are spoken in the lecture's own voice; the
  rest are skipped and counted. The work dir's `lexicon.json` gives
  recurring names and terms their pronunciation (`recitation/lexicon.py`):
  `as` respellings, `lang` reroutes, or exact `ipa`, applied at phoneme
  level; `draft-lexicon` seeds it with a cheap LLM sweep (never
  overwriting hand-edits), and audio signatures include per-section lexicon
  digests so editing an entry re-renders only the sections that use it.

- `lecturer/opening.py` writes the opening credits, which every reading begins
  with: a section numbered 0, recited and published like the others, so that the
  book's own keep their numbers. It is put together from `metadata.toml` (whose
  `comment` is read out), the usage records and `Reading.model_role`. No model
  writes it, since nothing could check a prize or a date one came up with.

- **Fish** (`recite --engine fish`), a second reciter beside Kokoro, for
  fiction. `runner.py` starts `audio.cpp`, a separate program named by
  `audiocpp_server` in `lecturer.conf`, and stops it at exit. `voices.toml`
  in the work dir gives each speaker a recording to imitate
  (`voices.py`); anyone without one is read by the narrator. `fish.py`
  sends one speaker per request, because the model drops lines when given
  several, checks each take by its length, silences and level, retakes the
  bad ones, and keeps every take in `audio/takes/`. What it is still unsure
  of goes to `audio/<reading>/review.md`, never to the terminal, which must
  not give the story away. Lexicon `ipa` entries become Arpabet
  (`arpabet.py`). Kokoro wants a stress mark right before the vowel, not
  before the syllable as dictionaries print it. `docs/planned/fiction.md`
  has the trial behind all this.

- `draft-voices -o <dir>` — novels only, no model, costs nothing: gives the
  narrator and everyone who speaks a different reader (`recitation/casting.py`),
  by matching the sex, age, accent and manner in `cast.toml` against
  the user's own catalogue of recorded readers
  (`~/.local/share/lecturer/readers.json`, a list of `Reader`s; not in the
  repo, and without it only the company is cast). The clip decides
  the accent, so a native speaker of French, Spanish, Italian or German gets
  someone reading in that language (`tongue`). The catalogue's accents are
  software's guesses and are sometimes wrong: only a listener can judge. It
  downloads one clip each into `voices/` and adds them to `voices.toml`,
  never changing what is there. Someone whose foreign speech the author has
  translated therefore has their own accent in English. A collection's
  stories share one `voices.toml`, so there it refuses.

- `find-readers` — builds that catalogue (`recitation/scouting.py`), adding to
  it and never changing who is there. From LibriTTS-R (English) and MLS
  (French, Spanish, Italian, German), and, since both number people as
  LibriVox does, whoever recorded in both: `also` in the catalogue, whose two
  clips are joined when fetched, and whose second language is what `audition`
  changes when asked for another sample. MLS is 13 to 29 GB a language, but
  the index of each file says who is speaking, and only that is read. Its
  transcripts have no punctuation. Having recorded in a language isn't being
  native in it: `speaks` is only ever set by a listener.

- `audition -o <dir>` — novels only, free: choosing the main voices by ear
  (`lecturer/controllers/audition.py`). Records five readers saying two of
  each main character's own lines, while the listener is already hearing the
  first, and works by single keys and plain text. Casting a voice changes `voices.toml`; a small part holding the
  chosen reader trades voices with the main one. Everything is kept in
  `auditions/`, so it can be stopped and carried on; without a terminal it
  only records. A list of candidates is dropped when the cast's description of
  the part changes. A part is settled once its table says `chosen = true`. A
  voice can also be saved to the company with a note, without casting it.

- `audition-review -o <dir>` — novels only, free: hearing the cast side by
  side (`lecturer/controllers/audition_review.py`), women then men, lowest
  first, so the easiest to confuse come together. `j`/`k` go round, `b` plays
  a voice back to back with the one most like it, `c` auditions others for the
  part. It lists the pairs that measure alike, those who talk to each other
  most first. `recitation/likeness.py` measures timbre from the Fish
  recordings, not the clips, since Fish shifts pitch by up to three semitones;
  its docstring has the trial. It says where to listen and never recasts.

- **The company** (`recitation/company.py`) is the readers somebody has
  listened to, upstream of any book, as the sigla canon is for citations:
  `company.toml` and a clip each, in `company_dir` (default
  `~/.local/share/lecturer/company`). Only a person's remark changes it, and
  it overrules the catalogue: "Brit with good French" makes someone English.
  Casting tries the company first. Accents and timing are judged by ear,
  never by a transcriber or a label.

- **Foreign words with Fish.** A voice whose clip holds good French reads
  French well inside English sentences, with no help; the clip matters more
  than any spelling. For other voices `lexicon.json` entries are sent as
  Arpabet, which only has English sounds. An entry's `from` (`fr`) says which
  language a word belongs to, and it is left as written for voices whose
  `speaks` in `voices.toml` lists that language.

- `--variant` on `recite` and `publish` names a `Reading`
  (`kinds/base.py`): for monographs the variant of the same name, for
  fiction `book`, `solo` or `cast`, the last two reading the one `glossed`
  script.

- `lecturer/figures.py` writes a book's pictures to `<work dir>/figures/`,
  with `figures.toml` listing where each appears, leaving out sections the
  kind of text skips. A person who can see it, or a model, writes what the
  listener should hear (`script`), drops a recording beside the picture, or
  sets `leave_out`. Entries are only ever added. A picture that only divides
  the text is flagged `scene_break`, suggested by code (a line's shape, or
  the same picture repeating alone between paragraphs) and open to
  correction; `settle_figures` turns it into an ordinary break before any
  later phase sees it.

  **Speaking them** (fiction only). Scripts keep the `[figure ...]` marker,
  and `speak_pictures` swaps in the answer just before reciting, so an answer
  can change without redacting again, which would undo hand edits. A
  recording wins, then `script`, then the ebook's `alt` unless it is a mere
  "[Illustration]". Where the marker stands decides who speaks: inside a
  sentence it is the author's words, said by whoever has the line; alone, it
  is a description, read by `describer` (a table in `voices.toml`; a fixed
  second voice in Kokoro) and left out by `recite --no-descriptions`. The
  model that labels speakers sees the marker for the first and nothing of the
  second, so the gloss cache never depends on an answer.

  `<ref>.wav` is played as it is, at the level of the voices around it;
  `<ref>.<speaker>.wav` is used where that member of the cast is speaking.
  This is how anything a reciter can't do gets into a book, such as
  Embassytown's two voices at once: make the clip by any means, leave it
  there, and recite.

- `draft-figures -o <dir>` — fiction only, billed: shows a model the pictures
  still without an answer, eight at a time with the text around them, and
  writes `script` (`redaction/pictures.py`). Same price check as `draft-cast`.
  Its work is marked `drafted_by`, and `doubt` where it said it wasn't sure;
  doubts are listed in `review.md` until somebody deletes the line. The
  listener can't check a description, so this is the one draft that needs
  someone who can see.

- `texts/` — source monographs (gitignored; copyrighted material).

- `elocution/` (or wherever `elocution_dir` points) holds
  `redaction/elocution/canon.py`'s tier 1 — `classical_sigla.toml` today,
  the shared sigla canon every book draws on. Not a work dir (it outlives
  any one book), but self-ignoring the same way, and gitignored from a dev
  checkout via `lecturer.conf` — see `docs/contributing.md`.

- Working directories (e.g. `./eros_magic`) are created by the CLI wherever
  `-o` points (`-d` belongs to cement's `--debug`). Each contains a copy of
  the source document, a `working_text` symlink to it, a `sections/`
  directory of extracted text + footnotes files, a `redactions/<variant>/`
  tree of manner-tagged utterances (plus `.unwoven.txt` leftovers), forked
  per weaving like `audio/`, an `audio/<variant>/` tree of per-section
  WAVs, `.m4a` files, an `.m4b`, and an `.m3u` playlist per variant — the final audio.
  **Weaving variants fork the tree** and live side by side: `book` (notes
  dropped), `glossed` (`--llm`), `verbatim` (`--verbatim-notes`). Within a
  variant, reciter changes (voice, speed) overwrite: each WAV's JSON `.sig`
  sidecar names the reciter and hashes the section's utterances, so re-runs
  keep unchanged sections, re-synthesise stale ones, and `publish` follows
  via mtime; the playlist records the reciter in a comment. Text outputs
  (`sections/`, `redactions/`) hold whatever the last run produced. A work
  dir may also carry `lexicon.json` (pronunciation) and
  `classical_sigla.toml` (this document's own tier-2 sigla,
  `redaction/elocution/canon.py`) — both hand-editable, both grown by a
  `draft-*` verb rather than regenerated wholesale — and, once a real
  `redact --llm` run has made at least one billed call, `gloss_usage.jsonl`
  (`redaction/usage.py`): one JSON object per run, appended rather than
  overwritten, recording that run's real input/output tokens, billed-call
  count, truncated-call count, provider label, and timestamp — the ground
  truth `estimate-gloss` extrapolates a per-paragraph output average from,
  since there's no API for predicting a call's output size ahead of time —
  and, once the faithfulness guard has rejected a response,
  `gloss_rejects.json` (every rejected attempt, kept for review, never read
  back as a cache). Each work dir contains a self-ignoring `.gitignore`.

## Commands

Everything routine is in the `justfile`:

- `just setup` — `uv sync` + install pre-commit hooks + provision
  `lecturer.conf` from `lecturer.conf.example` (once after cloning; never
  overwrites an existing `lecturer.conf`). See `docs/contributing.md`.
- `just lint` / `just fmt` / `just typecheck` / `just check` — ruff and
  ty, same as the commit hooks run.
- `just audio-cpp` builds the pinned `audio.cpp` from our flake, with the
  code for the few speech models listed there, into
  `~/.local/share/lecturer/audio.cpp`. A flake can't look at the
  machine, so the recipe asks `nvidia-smi` for the card and picks the package
  for its generation. `just fish` downloads the Fish model, separately, after
  showing the licence's limits and asking.
- `just run -o <dir>` — the whole chain to publish, default settings. The
  phases are verbs — `extract` (takes the document; a different one prompts
  before rebuilding from the top), `redact` (weaving + LLM flags),
  `estimate-gloss` (what a `redact --llm` run would still cost, spending
  nothing — see below), `recite` (`--variant/--voice/--speed/ --sections`),
  `publish`, `draft-lexicon` (drafts pronunciation entries, then stops for
  review), and `draft-classical`/`promote-classical` (draft this document's
  own `classical_sigla.toml` sigla, then graduate one into the shared canon
  — see `docs/classical-sigla.md`). Verbs resolve their own dependencies:
  free phases run on demand, glossing never runs implicitly.
- `draft-cast -o <dir>` — fiction only: reads the whole story once with the
  model, writes the cast and stops for review. `redact --llm` refuses to
  start without it. `--sections` on `redact --llm` and `estimate-gloss`
  limits what is billed (fiction only); the script still covers the book,
  and `review.md` lists what isn't glossed. Its spending goes to
  `cast_usage.jsonl`.
- `estimate-gloss -o <dir>` — what a `redact --llm` run would still cost,
  spending nothing; `redact --llm` is gated on the same estimate. See
  Glossing cost and caching below.
- `credits` — what Anthropic credit has been spent, from
  `redaction/ledger.py`'s machine-wide log
  (`~/.local/state/lecturer/credits.jsonl`): every paid call, with its cost,
  request id and organisation. No API reports the balance, so a person
  enters it (`--balance`, `--added`) and the verb says whether it matches.
  Estimates fall back on the log's average answer size when a book has no
  history of its own.

## Glossing cost and caching

How `redact --llm` is priced, gated, cached and accounted for. Each entry
records the real run that forced it.

- **`estimate-gloss`** — a distinct verb rather than a `redact --estimate`
  flag, since it doesn't do redaction's job. Loads the pipeline through the
  same layers `redact --llm` would before the glossator itself runs
  (`SeamMender`, then the glossator's own `gloss_cache.json` lookup, so
  already-cached paragraphs cost nothing and are excluded), and prices the
  rest with `count_tokens` (a free endpoint) for input; output is
  extrapolated from this book's own `gloss_usage.jsonl` call history, or
  flagged as unknown on a book's first-ever `--llm` run rather than guessed
  from another book's numbers. Printed as plain prose, not a table — the
  actual accessible form for a blind user, who can't glance at a dashboard
  to sanity-check a run's cost. Anthropic only for v1
  (`redaction/estimate.py`): OpenAI has different pricing and no
  identically-named free token-counting endpoint.
  `redaction/providers.py`'s `AnthropicProvider.count_input_tokens` mirrors
  `ask`'s own request construction exactly (system/context/effort/thinking,
  including the adaptive-thinking fallback), so the free count matches what
  a real call would actually be billed for; called with `system=None` in
  the estimator to isolate one paragraph's own request tokens from the
  cached system+chapter-context prefix (Anthropic's `cache_control` on the
  context block caches everything up to and including it, system prompt
  included) — diffing a paragraph's full-call count against its no-context
  count cancels the request's own cost out exactly, rather than
  approximating it from a separate placeholder call. Chapters are grouped
  by section _position_, not title text: two sections sharing a title (real
  in this corpus's PDF outlines) would otherwise collapse into one chapter
  and drop one context's tokens. A book with no `synopsis.txt` yet is
  priced with its own extra one-off call (`ensure_synopsis`'s real request,
  truncated the same way, `count_tokens`'d the same way) rather than
  silently reported as free — verified against `lull_bruno` (no synopsis
  yet): a real 208,322-token, roughly 1.04-dollar synopsis call correctly
  reported separate from the 438-paragraph per-paragraph total. Verified
  end to end against `eros_magic` and `temple_gates` (both already glossed
  some paragraphs, so gloss_cache.json correctly excludes those): real
  dollar estimates for the true remainder, no crash, no network spend
  beyond `count_tokens` itself; a synthesized `gloss_usage.jsonl` (13 real
  calls, 1 truncated) correctly turned the cold-start "output cost cannot
  be estimated yet" message into a full priced estimate matching the
  input+output arithmetic by hand (3.75 dollars input + 3.60 output =
  7.35); and an unpriced model (`--model claude-opus-4-7`, not in
  `estimate.py`'s pricing table) correctly abstained from a dollar figure
  while still reporting the real total token count, the same
  abstain-over-guess posture as `bibliography.py`'s `sniff_style` (pricing
  is keyed by family now, so any Opus is priced; an unlisted family such as
  Fable still abstains).
  `Glossator.calls`/`.gloss_input_tokens`/`.gloss_output_tokens`/
  `.gloss_truncated` baseline against the provider's own running counters
  at construction time specifically so `ensure_synopsis`'s call (made on
  the same provider instance, just before the Glossator is constructed, in
  `lecturer/controllers/redact.py`'s `Redact._default`) never pollutes the
  persisted per-paragraph average — verified by constructing a `Glossator`
  against a fake provider pre-loaded with nonzero input/output counters
  (simulating a synopsis call that already ran) and confirming
  `gloss_input_tokens`/`gloss_output_tokens` read back only what the
  Glossator's own calls added, not the pre-existing total. A truncated call
  (the `ValidationError` path in `AnthropicProvider.ask`) still counts
  toward `Glossator.calls` — the honest denominator for a per-paragraph
  output average is _billed calls_, not paragraphs, since a resumed run's
  cache hits cost nothing more — but contributes no tokens to
  `gloss_output_tokens` (there's nothing to add: `response` is local to the
  SDK's own post-parser closure and never reaches the `except` clause), so
  `gloss_truncated` tracks it separately for `gloss_usage.jsonl` to
  disclose rather than silently under-report. Persisting these counters as
  ground truth first needed `AnthropicProvider.ask`'s `max_tokens` raised
  from 8000 to 24000 (applied ahead of the estimator, which needed
  trustworthy counters first): a truncated call is billed by Anthropic in
  full but was never reaching `input_tokens`/ `output_tokens` at all, so
  persisting truncation-prone counters as-is would have baked in a silent,
  one-directional undercount that gets worse the more a run truncates.
  Raising the ceiling removes the truncation class outright — free, since
  billing is by tokens actually generated, not the ceiling — rather than
  trying to reconstruct usage from a truncated call after the fact, which
  would mean reaching into `anthropic.lib._parse`'s private internals to
  get at a `Message.usage` that never survives the SDK's own
  `ValidationError` unwind.

- **`--budget`/confirmation gate on `redact --llm`**: never let `--llm`
  spend anything silently. `Redact._default` computes the estimate, prints
  it, and requires either an interactive `y` or `--yes` before any billed
  call; an optional `--budget DOLLARS` refuses outright — never bypassed by
  `--yes`, the two flags stay orthogonal — the moment the estimate's
  _known_ portion alone (`Estimate.known_dollars`, a new property summing
  whatever's actually priced: input, synopsis, output) exceeds it, but
  falls through to the human on a cold-start book with unknown output cost
  rather than refusing every first run unconditionally. Building this
  surfaced that `Redact._default` was calling `ensure_synopsis` — a real
  billed call — before the `Glossator` even existed, let alone before any
  estimate could print; fixed by reading `synopsis.txt` off disk the way
  `EstimateGloss._default` already did, gating first, then drafting for
  real only after confirmation and attaching it post-construction via a new
  `Glossator.use_synopsis` (safe late — `_key` hashes paragraph inputs
  only). Also surfaced and fixed: `render_estimate`'s "nothing left to
  gloss" claimed `redact --llm` "would spend nothing" even when a pending
  synopsis draft meant it wouldn't — harmless as a pure report, false once
  a gate started reading that prose to decide what to tell a human; and
  `--provider openai`/local models, which have no free `count_tokens`
  equivalent, so `estimate_gloss_cost` can't run at all — the gate still
  runs via `_confirm_unpriced_spend` (a real remaining-paragraph count from
  `Glossator.pending_paragraphs`, no pricing), but `--budget` now errors
  out explicitly on that path rather than silently not applying, since a
  ceiling that silently checks nothing is worse than no ceiling. Verified
  for real via `ant auth login` (no `ANTHROPIC_API_KEY` in this session):
  `redact --llm --provider openai` against `eros_magic`'s real 262-entry
  `gloss_cache.json` correctly flagged every entry stale and refused
  non-interactively; `--budget 1` against a real 5.96-dollar estimate
  refused with the real numbers, unchanged by adding `--yes`; a real pty
  run showed the real prompt and honoured a typed `n`, exiting 1 with
  nothing spent. Then a real confirmed run —
  `redact --llm --yes --budget 10` against `ideas_and_ideals` (Yates 1984,
  untouched before this) — drafted its synopsis for real only after the
  gate passed, billed 91 paragraphs, correctly reverted 12 to verbatim on
  the faithfulness guard (`review.md`), left `gloss_cache.json` at exactly
  79 = 91 − 12 entries, and cost 3.45 dollars total — after which a
  follow-up `estimate-gloss` priced the remaining 12 from that run's own
  real `gloss_usage.jsonl` history instead of cold-starting, confirming the
  gate and `estimate-gloss` together hold end to end.

- **Edge case, surfaced switching this project's own default model**:
  `gloss_cache.json` was originally scoped per exact model version —
  `Glossator._key` hashed `provider.label` alongside the paragraph and its
  notes, so bumping `DEFAULT_MODELS`' Anthropic default (`claude-opus-4-8`
  → `claude-opus-5`) silently orphaned every entry a prior run made.
  Confirmed against `eros_magic`'s real cache (145 entries): 150 remaining
  paragraphs under the old default, 295 under the new one.
  `Redact._default` warns before spending anything:
  `Glossator.stale_cache_entries` (sharing its paragraph walk with
  `pending_paragraphs` via the private `_annotated` generator, so the two
  can't drift apart) counts entries matching no paragraph in the current
  script, and `redact --llm` logs that count before any billed call. Not
  proof of a model change (an edited source or weaving pipeline orphans
  entries too), but the likeliest cause and cheap to check.

  **Now keyed by model family, not version.** Opus 5 was doing the job
  well and Sonnet wasn't, so a new release of the _same_ family should
  reuse what an older one glossed rather than re-bill the book; a
  different family still starts fresh. `DEFAULT_MODELS`/`TAGGING_MODELS`
  name families (`claude-opus`, `claude-haiku`) and `AnthropicProvider`
  resolves one to the newest version `models.list()` returns, so the
  default follows releases with no edit here (Fable is deliberately
  never a default; an exact `--model` ID is used as given). `_key` hashes
  `providers.family_label(provider.label)` (`anthropic/claude-opus`);
  `Glossator._lookup` — and `TongueInterpreter._ask` for
  `tongue_cache.json` — tries every version label the provider lists
  (each ID plus its undated alias) on a miss and moves a hit under the
  family key, persisted with the next cache write, so pre-change caches
  migrate in place rather than being re-keyed by a separate tool.
  `estimate.py`'s pricing and cache-minimum tables and its usage-history
  match key on family too. Verified on `eros_magic`: `estimate-gloss`
  resolved `claude-opus-5-5` and priced only the 80 truly pending
  paragraphs (the 218 opus-5 glosses migrated, not orphaned), then a real
  `redact --llm --budget 20` billed exactly those 80 for $3.48 against a
  $3.29 estimate. Every one passed `_faithful` — including the 55 rejects
  with no visible cause and the 3 dash cases — so `gloss_rejects.json`
  stayed empty and what failed under opus-5 is still unknown. Not
  verified: whether a family's pricing actually holds across versions
  (assumed), and Opus 5.5's real cache minimum (opus-5's 512 assumed).
  No `--sections`-style scoping exists on `redact`; the cache is
  paragraph-cheap on a re-run regardless.

- **Found completing `eros_magic` for real, glossing under
  `claude-opus-4-8`**:
    - `AnthropicProvider.ask` used `messages.parse` (non-streaming); the
      SDK refuses that outright once `max_tokens` crosses ~21333 —
      `3600s * max_tokens / 128000 > 600s`, its own fixed heuristic,
      unconditional on how long a call actually takes — and this session's
      earlier `max_tokens` raise (8000 → 24000, for `count_tokens`-honest
      usage counters) crosses it. Nothing in prior testing
      (`count_input_tokens`, a free endpoint with no such guard) made a
      real generation call, so this only surfaced glossing a real chapter.
      Fixed by switching to `messages.stream()` + `get_final_message()` —
      same `ParsedMessage` return shape, same `.usage`/`.parsed_output`,
      verified against a real minimal call before re-running.
    - The SDK's own default `max_retries` (2, for 429/5xx with backoff)
      wasn't enough to ride out two separate transient
      `Internal server error` 500s mid-run — each required a manual
      re-launch. `AnthropicProvider`'s client now sets `max_retries=6`: a
      long book is dozens of sequential calls, so more headroom costs
      nothing on the common case.
    - `AnthropicProvider` never tracked
      `response.usage.cache_creation_input_tokens` /
      `cache_read_input_tokens` (both `Optional[int]`, `None` when unused)
      — only `input_tokens`/`output_tokens`. Since a real run's
      cache-write/read charges are a real part of the bill (1.25x/0.1x of
      input price), any "actual cost" built from the old counters silently
      understated it — surfaced asking how the pre-run estimate compared to
      what `eros_magic` actually cost, and the honest answer was "can't
      tell you, the real number was never fully captured." Added
      `AnthropicProvider.cache_creation_input_tokens`
      /`.cache_read_input_tokens`, `Glossator.gloss_cache_creation_tokens`/
      `.gloss_cache_read_tokens` (baselined the same way as the other
      `gloss_*` counters), and matching fields on `usage.UsageRecord` —
      defaulted to `0` so the one real `gloss_usage.jsonl` record already
      on disk (`eros_magic`, written before this fix) still parses via
      `UsageRecord(**json.loads(line))` rather than getting silently
      dropped by `load_usage`'s own `except (JSONDecodeError, TypeError)`.
      `redaction/estimate.py` gained a public `price_tokens(model, ...)` —
      the one pricing formula, shared by the module's own forward-looking
      estimate and by `lecturer/phases.py`'s post-run real-cost log line,
      so the two can't drift apart the way they just had.
    - A `ProviderError` mid-run (either of the two 500s above) unwinds past
      `_redact_phase`'s `append_usage(...)` call entirely — real billed
      calls a crashed run already made (and already cached, so not
      re-billed) were simply never recorded in `gloss_usage.jsonl`,
      silently shrinking the sample a later `estimate-gloss` extrapolates
      from. `_redact_phase` extracted a
      `_persist_usage(app, directory, job)` helper, called from
      both the success path and the `except ProviderError` branch — a
      Glossator's own counters survive the exception unwind (the object
      itself isn't destroyed), so whatever it billed before the failure is
      still readable and gets persisted either way. Verified with a
      synthetic provider whose second call raises mid-script: the first
      call's real tokens (cache tokens included) land in
      `gloss_usage.jsonl` even though the overall `redact()` call raises.

Use `uv` for all dependency management (`uv add`, `uv add --dev`), never
pip. direnv activates the venv; `.envrc` runs `uv sync` on entry.

## Conventions

- Canadian/British spelling in prose, docs, comments, and user-facing
  strings (colour, behaviour, artefact, -ise).
- If the user makes a spelling mistake or typo (in prose, identifiers,
  anywhere), point it out rather than propagating it into code.
- Ruff handles formatting and linting; config lives in `pyproject.toml`
  (line length 100, py313). ty type-checks the whole project on its
  defaults — no config section — and both run in the commit hooks.

## Pending

`STATUS.md` is the record of what is open and why; keep it current in
the same commit as the change that opens or closes an item.

Scoped work not yet started lives in `docs/planned/`, one self-contained
spec per file, deleted once it's settled:

- `pytest-suite.md` — no `tests/` directory yet. CLI smoke tests standing
  in for what is currently checked by hand (`--help` for the app and all 10
  verbs, plus real `estimate-gloss` and `extract` dry runs against an
  existing work dir), and unit tests for `lecturer.workdir.prepare_workdir`
  and `_reconcile` (directory creation, the `working_text` symlink).
  End-to-end tests (redact/recite/publish) are out of scope until a real
  copyleft-licensed document turns up to run through the full chain.
- `shared-canon.md` — a cross-person citation canon beyond
  `canon.py`'s per-machine tier 1.
- `fiction.md` — full-cast audiobooks of novels: an LLM gloss of
  who speaks and how, casting, and a Fish Audio reciter alongside Kokoro.
