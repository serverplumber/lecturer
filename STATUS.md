# Status

**Prototyped to deliver; now in long-tail hardening.** Lecturer was built
fast to get real books to a listener, and it did: several monographs have
been taken end to end to a tagged `.m4b`. The work since has been the other
half: finding what a real run breaks, closing it, and writing down what is
still open so it can't be forgotten.

This file records both, as of the commit noted at the top of each list. An
entry leaves "Open" by being fixed, or by being moved to "Deliberate" with
the reason it stays.

---

## Hardened

As of `453df1c`. Most items were found on a real run against a real book,
not in a synthetic test.

- **Streaming, not `.parse()`.** Raising `max_tokens` to 24000 crossed the
  Anthropic SDK's fixed non-streaming heuristic (~21,333), which refuses
  the call before it reaches the network. `count_tokens` has no such guard,
  so every pre-flight check passed and the first real chapter failed.
  `AnthropicProvider` now streams.
- **Retry headroom.** Two transient 500s each stopped a long run under the
  SDK's default two retries. Raised to six; a book is dozens of sequential
  calls.
- **Billed calls that never reached the counters.** A truncated response is
  billed in full, but its usage dies inside the SDK's `ValidationError`
  unwind. Fixed by raising `max_tokens` (billing is per token generated,
  not per ceiling) and counting any remaining truncations separately so the
  usage record discloses the gap rather than understating spend.
- **Prompt-cache tokens priced.** Cache writes (1.25×) and reads (0.1×)
  weren't tracked, so no real run's cost could be reconciled with its
  estimate. Now tracked end to end, priced by one shared `price_tokens`
  used by both the estimate and the post-run report.
- **Usage survives a crash.** A `ProviderError` mid-run skipped the usage
  write, silently shrinking the history the estimator extrapolates from.
  Now persisted on both paths.
- **No silent spend.** `redact --llm` prints an estimate and requires `y`
  or `--yes`; `--budget` refuses on the known portion and is never bypassed
  by `--yes`. The synopsis draft (itself a billed call) moved behind the
  gate. On providers with no free token count, `--budget` errors rather
  than silently checking nothing.
- **Caches survive a model release.** The gloss cache was keyed by exact
  model version, so a default-model bump orphaned 145 real entries.
  Defaults now name a family (`claude-opus`, `claude-haiku`) resolved to
  its newest release, and the gloss and tongue caches are keyed by family;
  entries under an older version label move to the family key on first
  lookup instead of being re-billed. A different family still starts
  fresh, and orphaned entries are still counted and reported before any
  billed call.
- **Glued footnote anchors.** Some EPUB markup keeps the word space inside
  the anchor (`Bogomils<sup>37 </sup>into`); replacing the anchor
  wholesale glued the words, and the faithfulness check then rejected the
  model's correctly spaced text. The space is now re-emitted after the
  marker. This was 19 of `eros_magic`'s 77 rejects.
- **Rejected responses kept.** A response the faithfulness check rejects
  was discarded, losing a billed call with no way to judge it. Now kept in
  `gloss_rejects.json`, never read back as a cache, so a retry still
  happens; when the check later accepts a kept response it is replayed
  into the cache with no call made.
- **Whitespace-blind faithfulness.** Every reject traced to a cause was a
  one-space difference at an anchor where the model's spacing was right.
  The check now compares letter for letter with whitespace ignored;
  paraphrase, reordering and dropped text still fail.
- **Feature probing over model lists.** Adaptive thinking is tried and
  dropped on the specific 400 a model without it returns, rather than kept
  in a list that goes stale.
- **Type checking.** `ty` added, and what it found fixed.

---

- **EPUB text flattened or lost.** A survey of every EPUB in `texts/` found
  words run together at line breaks (1,298 places in the Hazlitt), 3² read
  as 32, table rows dropped, HTML comments read aloud, and a Part's heading
  read at the end of the section before it. All fixed in
  `extraction/epub.py`. Exponents and primes, which a voice misreads, are
  now entered in `lexicon.json` by `redaction/notation.py`.
- **Endnotes lost without a word.** All 595 of Sloterdijk's _You Must Change
  Your Life_ went missing, and their numbers were read aloud in the text.
  The notes were marked as notes but the links to them were not, so they were
  taken out before anything had paired them; then a notes chapter in a layout
  `endnotes.py` can't read was wiped regardless. Now nothing is removed until
  it is paired, and marked notes nothing points to raise a warning.

## Open

As of `4158dd0`. The first ten entries came out of a code review on
2026-10-15; each was reproduced or measured on the real corpus, not
reasoned about alone, except where an entry says otherwise.

### Raised figures in PDFs are taken for note anchors

**Gap.** `pdf.py` makes every superscript number a footnote marker, so an
exponent in a PDF would be dropped with the notes. In a PDF whose notes don't
pair up, it runs into the number before it instead.

**Trigger.** The first PDF with mathematics in it. None is in `texts/` yet.

### The shared canon speaks Cicero's "Leg." as Philo's

**Gap.** Tier 1 (`elocution/classical_sigla.toml`) maps "Leg." to "On the
Embassy to Gaius". Classical runs first in `default_systems()`, so every
book on this machine now speaks "Cicero, Leg. 2.22.9" as "Cicero, On the
Embassy to Gaius two, twenty-two, nine". `philo.py` leaves "Leg" out on
purpose, because this corpus cites three different works under it.

**Why it exists.** `draft.py`'s `_known_sigla` compares sigla as exact
strings, so "Leg." didn't count as known against philo's and Stephanus's
"Leg", and `collisions()` couldn't see the ambiguity because Cicero isn't a
confirmed bibliography author. All five tier-1 collisions with other
systems are trailing-period variants; the other four ("Ant.", "Abr.",
"C. Ap.", "Spec. Leg.") mean the same work and are harmless.

**Closing it.** Remove "Leg." from tier 1; compare sigla with a trailing
period ignored; give a system a way to mark a siglum as deliberately
unresolved, so a draft can't fill it in.

**Trigger.** Now; it is wrong in every book that cites "Leg.".

### `promote-classical` can't promote one entry

**Gap.** `canon.py`'s `promote` copies every resolved tier-2 entry at
once. `docs/classical-sigla.md` says a document-specific correction can
stay in tier 2 forever, but nothing lets it: promoting anything promotes
everything. This is how "Leg." reached tier 1.

**Closing it.** Promote named sigla, or let a tier-2 entry opt out.

**Trigger.** Now; the next promote repeats the problem.

### Phantom PDF notes from a relaxed note-start pattern

**Gap.** `_NOTE_START` accepts "N text" as well as "N. text" since
3058347 (for Kingsley's article). A wrapped note line that begins with a
volume or page number now opens a new note: `temple_gates` has about 20
out-of-sequence notes such as `n292` ("(Tübingen: Mohr Siebeck, 2012)…")
and `n230` ("n. 11; Ronald F. Hock…"). Each truncates the real note it
was torn from, and the phantom never pairs with an anchor.

**Why it exists.** The change was verified on Kingsley alone, not against
the corpus it could regress.

**Closing it.** Accept a period-less number only when it continues the
page's note sequence, or only when the document never uses "N.".

**Trigger.** Now; `temple_gates` is the validated corpus.

### A citation list swallows the next book's numeral

**Gap.** `_merge`'s continuation group takes any number after "; " or ", "
as another locator for the same siglum, so "Rom 8:28; 1 Cor 2:9" is spoken
as "Romans eight, twenty-eight; one Cor 2:9". About 15 occurrences in
`temple_gates`' Pauline citation lists.

**Closing it.** Don't continue onto a number that a numbered siglum
("1 Cor", "2 Kgs", ...) immediately follows.

**Trigger.** Now.

### Replacing a work dir's book keeps the old book's state

**Gap.** `_reconcile` clears `sections/`, `redactions/` and `audio/` but
keeps `synopsis.txt` (never regenerated while it exists, so the new book is
glossed with the old book's synopsis as context), the tier-2
`classical_sigla.toml`, and `gloss_usage.jsonl` (which would skew the new
book's output estimate). The prompt names only "caches and lexicon.json",
and the docstring says these survive "only for the same book".

**Closing it.** Clear or move aside every per-book file on a book change;
keep only what is keyed by content.

**Trigger.** The next time a work dir is reused for another book.

### Files from an earlier extraction are never removed

**Gap.** `write_sections` and `write_redactions` write the current files
and leave older ones in place, and `read_redactions` reads every `*.txt`.
`temple_gates/sections/09_bibliography.footnotes.txt` is from 07-14, every
other file from 08-16. If section splitting changes, recitation reads the
stale sections alongside the new ones.

**Closing it.** Clear the directory, or the stems not written this run,
before writing.

**Trigger.** The next extractor change that moves a section boundary.

### espeak language-switch markers may be spoken

**Gap.** On a mixed-script word espeak emits `(en)…(el)` into the phoneme
string, and kokoro-onnx's vocab filter keeps `(`, `e`, `n` and `)`. 3 of
329 Greek utterances in the corpus have Latin lookalike letters
(`γοήtες`, `τõυ θεοῦ`, both in `temple_gates`), which `LanguageTagger`
keeps inside the Greek run on purpose. French with an English loanword and
lexicon `lang` entries of `he` or `ar` do the same.

**Not verified by ear.** The phoneme strings were checked; the audio was
not, and no listening so far has noticed it. It may be inaudible.

**Closing it.** Listen to the two `temple_gates` cases first. If audible,
map lookalikes to Greek inside a Greek run and strip markers before
synthesis.

**Trigger.** A listen.

### `TongueInterpreter` splits words mid-word

**Gap.** `_locate` uses `text.find()` with no word boundary: tagging "et"
splits "The beta version" into "The b" | "et" | "a version". A phrase that
occurs twice in one stretch is tagged only the first time.

**Closing it.** Match on word boundaries, every occurrence.

**Trigger.** The next `--interpret` run.

### Some EPUB footnotes vanish without a trace

**Gap.** A note attaches only to a leaf section whose text carries its
marker; front and back matter take none, and an unanchored note doesn't
reach `.unwoven.txt` either. 1 note is lost in _Eros and Magic_ and 4 in
Harnack vol. 1, with nothing reported.

**Closing it.** Give front/back matter their notes, and put unplaced notes
somewhere a human will see them.

**Trigger.** Now; it contradicts "nothing is silently dropped".

### Spend that never reaches the usage record

**Gap.** `_redact_phase` catches only `ProviderError`, so a Ctrl-C during
a long `redact --llm` drops every billed call from `gloss_usage.jsonl`.
The synopsis draft is billed but never recorded or included in the
post-run cost line (about $1 on `lull_bruno`).

**Closing it.** Persist usage in a `finally`; record the synopsis call as
its own usage record.

**Trigger.** Now; same class as "Usage survives a crash".

### No test suite

**Gap.** Nothing under `tests/`. Correctness so far rests on end-to-end
runs against real corpora, whose outputs are diffable but not held to a
suite.

**Why it exists.** Prototype phase: real books were the forcing cases, and
synthetic fixtures for a copyrighted corpus are their own project.
`docs/planned/pytest-suite.md` has the plan.

**Closing it.** Pure functions first, since they need no fixtures:
`_faithful`, `_locate`/`_split`, `load_usage`'s backward compatibility with
older records, `price_tokens`. Then the deterministic layers against small
hand-written excerpts.

**Trigger.** Now. This is the phase.

### `TongueInterpreter` lags `Glossator`

**Gap.** The second LLM layer missed the hardening the first one got. Its
cache is written in place rather than via `.part` and rename; its calls and
tokens aren't counted or persisted; a batch with no usable answer returns
nothing and is not reported, where a failed gloss is reported in
`review.md`. `--interpret` and `draft-lexicon` both spend without the
estimate-and-confirm gate `redact --llm` has, and `draft-lexicon` writes
`lexicon.json` only at the end, so a crash mid-sweep loses everything
already billed.

**Why it exists.** The glossator is the expensive layer and was hardened
first; the interpreter runs on the cheap tier.

**Closing it.** Atomic cache write; usage counters and a usage record;
failed batches reported the way `RevertedParagraph` reports failed
paragraphs.

**Trigger.** Now; it is the same work already done once.

### `OpenAIProvider` doesn't count truncated calls

**Gap.** `LengthFinishReasonError` returns `None` with nothing recorded, so
usage on the OpenAI and local-server path can understate what was
generated.

**Closing it.** Count it the way `AnthropicProvider.truncated` does.

**Trigger.** Now; small.

### Scanned and outline-less PDFs have no extractor path

**Gap.** A PDF with no text layer, no outline and no font-size profile
extracts with every footnote discarded (`_pairing_holds` warns rather than
failing silently).

**Why it exists.** Parked until a forcing case arrived. Upstream tools were
evaluated: MinerU strips footnotes and is out; Marker reuses an existing
text layer and is the candidate.

**Trigger.** Met. Graf's _Magic in the Ancient World_ and Yates'
_Art of Memory_ and _Lull and Bruno_ are genuine blobs; Williams'
_Rethinking Gnosticism_ has a text layer but no outline, which is exactly
Marker's fit. Wiring it in is the remaining work.

Kingsley's "Empedocles for the New Millennium" is a near miss with a
different cause: it has a real note size and its note text parses, but
OCR errors in the superscript digits leave only 37% of notes paired,
under `_pairing_holds`'s 50% floor, so every footnote is still discarded.

### Endnotes chapters aren't recovered from PDFs or every EPUB

**Gap.** `extraction/pdf.py` only pairs per-page footnotes. _Tree of
Gnosis_ (bare-digit endnote markers, no separable Notes section detected)
and _Out of This World_ (OCR-corrupted besides) recover 0 footnotes. The
Italian EPUB _I miti dei dualismi occidentali_ also extracts 0, re-checked
2026-10-07, as do Yates' _Giordano Bruno and the Hermetic Tradition_ and
the Hazlitt EPUB; whether each is a markup gap or a genuine absence is
unexplored. Separately, a PDF note continued over two page breaks loses its
third page to body text: continuation is checked against the page the note
started on, not the last page it reached.

**Why it exists.** `extraction/endnotes.py` covers the EPUB endnotes
chapter shape seen so far; no PDF has needed it yet.

**Trigger.** Two books are already blocked on it; building it unblocks
both at once. _Tree of Gnosis_ is also the only corpus for the second
bibliography style (`docs/bibliography-styles.md`).

### Assumptions behind family-keyed pricing

**Gap.** Pricing and the cache minimum are keyed by model family, on the
assumption that a family's prices hold across versions. Opus 5.5's real
prompt-cache minimum is unmeasured; Opus 5's 512 tokens is assumed.

**Closing it.** Check both against the published pricing and one real
billed call's cache-write count.

**Trigger.** The next real `redact --llm` run, or a price change.

### Opus 5 rejects whose cause was never found

**Gap.** Under Opus 5, 55 paragraphs failed the faithfulness check with
no visible cause, and 3 more at a dash or bracket glued in the book
itself. All of them passed under Opus 5.5, so `gloss_rejects.json` is
empty and what failed is unknown rather than fixed.

**Trigger.** A reject that recurs; it will be kept with its response
this time.

### Loose ends in Fish and casting

- A collection's stories would share one `voices.toml`, so `draft-voices`
  and `audition` refuse them.
- `just audio-cpp` has only been built for one card, an RTX 40. `just fish`
  downloads the model; `recite` itself only says where it expects it.
- A take that repeats a phrase passes every check if its length is plausible.
- There is no way to say "use this take" for one line.
- Published files don't say that the voices are synthetic.
- `voices.toml` holds one voice for each part, so a character who speaks in
  two at once has to be recorded by hand and played as a picture's answer.
- The catalogue's accents are often faint: LibriVox volunteers tend to read
  in a neutral voice. OpenSLR 83 has speakers from Britain and Ireland who
  name their own dialect. Clips from it can be put in `auditions/` by hand;
  `find-readers` doesn't look there.
- What `recitation/likeness.py` calls alike was set from which recordings
  share a reader, not from what listeners confuse.

### Loose ends in pictures

- `draft-figures` has only been run against a stand-in for the API. The
  descriptions so far were written by a model in a session, not through the
  prompt, which is therefore untested.
- Fish hasn't read a description yet, and Kokoro's reading of them hasn't
  been judged by ear.
- A monograph's pictures are laid out in `figures/` but never spoken: the
  kind puts them back as printed.
- `review.md` is written by `redact`, so it goes on listing a picture that
  has been answered since. `extract` gives the current count.

### Patristic sigla collide with Stephanus

**Gap.** "Apol." and "Leg." in chapter.section form (Justin, Apuleius,
Tertullian; Philo, Cicero) lose to Plato's identically spelled Stephanus
sigla under the priority tie-break. Citation review reports 21 such spans
in `temple_gates`; none was found mis-spoken as Plato, but that check was
by hand. Since tier 1 gained "Leg.", those spans no longer reach review:
they convert, some of them wrongly (see the first Open entry).

**Closing it.** The `patristic_sigla` system planned in
`docs/elocution.md`.

**Trigger.** Evidenced in one corpus already.

### Smaller

- **Elocutor is slow:** about 30 ms per paragraph, a minute per book, since
  the 299-branch merged pattern runs twice per utterance.
- **The Kokoro model download isn't checksummed** (`kokoro.py`'s `_fetch`),
  at odds with hermetic builds.
- **A blank line inside an utterance breaks the redactions round trip:**
  the untagged second half is dropped on read. Latent — none of 470 real
  cached glosses contains a newline.

---

## Deliberate

Known, scoped, and staying until something forces them.

- **"Ann." in `temple_gates`** pairs with both Tacitus and Suetonius. It is
  a citation slip in the book itself, left as a stub for a human to settle
  against the text, by design.
- **Trailing fragment letters** ("57.18.5a", Cassius Dio's critical-edition
  numbering) strand the letter. One occurrence in the corpus. Trigger: a
  second.
- **Diels' volume/page shape** ("DK 1. 289.17"), distinct from the fragment
  grammar `diels_kranz.py` implements. Seen in one corpus. Trigger: a
  second.
- **Bibliography heading pattern is English-only.** A non-English heading
  yields a correct section but no parsed structure. Trigger: a non-English
  monograph.
- **Bekker numbering** is a closed citation system of the same shape as the
  implemented ones. Trigger: a book that cites Aristotle that way.
- **No per-chapter scoping on `redact`.** Re-runs are already
  paragraph-cheap via the cache; the stale-cache warning covers the costly
  case.
