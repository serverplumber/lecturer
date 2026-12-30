# Spec: fiction — glossed audiobooks, solo or full cast

Status: phase 1 built, except for tracing a page of _Flatland_ through it;
phase 2's survey and gloss built and scored on _The Sun Also Rises_ as
printed: 99.1% of speakers match PDNC, for $4.77. Not yet tried with the
quotation marks stripped, or on a novel the model can't have memorised.
Phase 3's trial done (see What the trial found), and a first Fish reciter
built: `recite --engine fish --variant solo` or `cast`.
Independent of the other specs in
`docs/planned/`. Written for handoff to a fresh session — self-contained.
Facts about speech models were read from their documentation and source on
2026-12-24; nothing has been run or listened to yet.

## Purpose

Gloss a novel the way the pipeline already glosses a monograph, then
perform it, with one narrator or a full cast. The gloss is the point.
Handing fiction straight to a speech model gets either a flat reading or a
guess, because who is speaking, what they sound like and what is going on
under a line all have to be understood first, and that takes an LLM.

Good dialogue makes this unavoidable. It is written with "he said" or with
nothing at all, and no adverb to say how. The delivery is in the
situation, not on the page.

It is also the forcing case for making the pipeline handle kinds of text
other than the monograph. Technical books, with mathematics and diagrams,
are meant to follow. Fiction is the cheap way to find out whether a new
kind of text can be added without disturbing the ones already there, so the
boundary matters as much as the novels do; see Architecture.

## Decisions already made

- **Two ways to perform a gloss: solo and cast.** Cast gives each character
  a voice, and distinct voices carry a scene even where the direction is
  weak. Solo is one narrator shading every character, which is the right
  reading for many books whose narrator is the main character. Both come
  from the same gloss.
- **The who's who is context for the model**, not something spoken. It can
  therefore draw on the whole book; there is no listener to spoil.
- **Fish Audio's models** are the target engine for fiction. Kokoro stays
  the default for monographs, where saying a rare name the same way every
  time matters more than expression, and is fiction's fallback.
- **Speech is generated locally, not through Fish's hosted API.** On
  2026-12-24 the API charged about 25 dollars for a 90,000-word novel with
  Drama 3, or 7.50 with s3-pro: too close to the price of a finished
  audiobook. The text would also leave the machine, under terms that allow
  training on it.
- **Generation speed is not a constraint.** Quality and control come first.
- **Checkable by a human, in plain text, without needing much of it.** The
  same standard as the monograph pipeline. The cast, voices, speakers and
  delivery notes are text files that read well in a terminal or a screen
  reader, and `review.md` says where to look, so checking means a short
  list and not the whole book. Expect fewer people to check fiction, since
  the stakes are usually lower: a wrong voice is a nuisance, where a wrong
  citation misleads. So every doubt has a sensible default, and an
  unchecked run still gives a good audiobook.
- **Terminal messages don't give away the plot.** They report counts and
  file names; the detail stays in the files, for whoever opens them.
- **Text types know nothing about each other.** Monograph code never
  mentions fiction, nor the reverse.
- **The book decides what it contains; the type decides how that is
  performed.** Novels have footnotes, diagrams and mathematics too.

## Benchmarks

In the order they are attempted. The first four are the working texts; the
last two are the exam.

1. **Hemingway, "Hills Like White Elephants"** (1927). A few pages, almost
   all of it two people talking, with hardly a tag, about something neither
   of them names. A flat reading misses the story, so it tests delivery and
   little else. Short enough to check every note by hand and to hear many
   times over. The characters are "the American" and "the girl", so the
   cast list has to accept epithets.
2. **Hemingway, _The Sun Also Rises_** (1926). Long runs of untagged talk,
   a real cast, and a first-person narrator who is also a character, so it
   is the book to hear both solo and cast. In PDNC (below), so the speakers
   can be scored.
3. **Milne, _Winnie-the-Pooh_** (1926). Also in PDNC. The opposite problem:
   the tags are plain, and the voices are everything. An Eeyore who sounds
   like Piglet is a failure anyone can hear. It also has hums to be spoken
   or sung, comic misspellings, Capitals used for Importance, and a frame
   in which the narrator tells the stories to Christopher Robin, who is
   also in them.
4. **Abbott, _Flatland_** (1884). A first-person novel with diagrams and
   some geometry, so it tests the architecture and not the acting. Until
   something can describe a figure, it passes if the captions are read, the
   diagrams are listed in `review.md`, and nothing is garbled.
5. **Cormac McCarthy, _Stella Maris_.** The ultimate test. The whole book
   is conversation between two people, with no quotation marks, no tags and
   no narration to lean on. Attribution is pure turn-taking, which has a
   failure of its own: lose one turn and every later line in the session is
   swapped. Missing apostrophes matter too: "cant" and "wont" are real
   words with other pronunciations.
6. **Irvine Welsh.** Scots written as it sounds, dialogue opened with a
   dash, and in _Trainspotting_ a narrator who changes from chapter to
   chapter without announcing it. Accent belongs to the character, and the
   spelling is a pronunciation guide that a speech model may read as
   misspelt English.

The first four are in the public domain in the United States, going by
their dates, so audio from them can be shared there; check the rules
elsewhere first. None of the six is in `texts/` yet.

**Project Dialogism Novel Corpus** (PDNC) **tests the gloss.** Its
annotators did by hand what the speaker half of this gloss does: 28 novels
with every quotation labelled (`quotation_info.csv`: text, byte spans,
speaker, addressees, quote type) and every character listed
(`character_info.csv`: aliases, gender, major or minor). Run our gloss over
the same text and compare. Two limits:

- It says nothing about delivery, which has no answer key anywhere.
- It has quotation marks. Stripping them out of its text gives a version
  closer to McCarthy with the answers still known.

A model may also have memorised novels this well known. The repository
declares no licence, so fetch it locally and never commit it.

**How each half is judged:**

- _Speakers:_ scored against PDNC, overall and by quote type, with the
  share left `unknown`. For the two-handers, count the points where the
  turns swap.
- _Delivery:_ by ear. Play the same scene blind, three ways: no notes, our
  notes, and the notes from a different scene. If ours don't beat the other
  two, the gloss is adding nothing.

## Pipeline

1. **Survey** (one call over the whole book). Built, as `draft-cast`.
   Drafts `cast.toml`: a synopsis, then id, name or epithet, aliases,
   gender, age, the languages they speak and their accent in each, what the
   person is like, and how that should sound. Hand-editable, never
   regenerated. Two names that may be one person (a disguise, a withheld
   identity) stay separate, with separate voices, and the suspicion is
   noted in the file: one voice for both would reveal the twist. It also
   suggests a reading; see below.
2. **Who's who** (per chapter). Which cast entries appear, what each is
   called there ("the tall man" is `holmes`), and who is narrating. Context
   for step 3. Not built: the gloss reads the cast and the whole chapter,
   which was enough for _The Sun Also Rises_.
3. **Gloss** (per scene). Speaker and delivery together, since both come
   from the same reading of the scene; see below.
4. **Casting**, for the cast reading only. Built, as `draft-voices`: code
   matches each character's sex, age, accent and manner in `cast.toml` to a
   recorded reader, no model involved, and writes `voices.toml`, which is
   hand-editable. Everyone who speaks gets a voice of their own; with over a
   thousand readers there is no need to share. Novels only so far, since a
   collection's stories would have to share the one file.

The voice count comes out of step 4. It can't come first, since it depends
on knowing who speaks.

### Readings

| Reading | Script | Voices |
|---|---|---|
| `book` | `redactions/book/`, no LLM | One, reading plainly |
| `solo` | `redactions/glossed/` | One, shading each character by the delivery notes |
| `cast` | `redactions/glossed/` | One per character |

Solo and cast share one script, so the gloss is paid for once and corrected
once, and a book can have both. The choice is made at `recite`, and the
audio goes to `audio/solo/` and `audio/cast/`, side by side. Solo needs no
casting: the narrator's voice is the only one, and the user may name it in
`voices.toml`.

**A first-person narrator is the character.** In the cast reading, Jake's
narration and Jake's dialogue share a voice. The who's who says who is
narrating each chapter, so a book that changes narrators changes voice with
them.

**The survey suggests a reading**, at the top of `cast.toml`: solo when a
main character tells the story, cast otherwise. It gives its reason, and
the line can be edited like any other:

```toml
reading = "solo" # Jake tells the whole story and is in every scene
```

`recite` and `publish` follow it unless told otherwise with `--variant`.
With no gloss there is nothing to follow, and the reading is `book`.

### The gloss

A scene is whatever the author marks off: a chapter, or a stretch between
breaks inside one. A chapter with no breaks is one scene.

Built, in `redaction/dialogue/`. The synopsis, the cast and the full
chapter as a cached prefix, then one scene at a time. Code cuts the text
into numbered pieces wherever speech starts or stops, and the model returns
only labels for the numbers, never the words. It can't change the author's
text, and it costs less, since writing is the expensive half. For each
piece it returns:

- its number
- the speaker: a cast id, `narrator` or `unknown`
- the language, where it isn't the book's own, and the language being
  spoken where the author has translated it
- a delivery note, only where a plain reading would be wrong

**The delivery note is a reading of the scene.** It is what a director
would tell the actor ("she has decided to stop answering him and is being
polite"), inferred from everything around the line. It does not need words
in the text to justify it: requiring that would leave the best dialogue
flat.

**Restraint is the default.** Most lines get no note. The writer left the
adverb out on purpose, and a note on every line puts them all back.
Overacting is the failure to watch for.

The note stays in plain language in the script, and each reciter translates
it: Fish into its bracketed tags, Kokoro into nothing, or at most a change
of speed.

### Languages and accents

Two separate facts, kept in two places:

- **What language the words are in** belongs to the stretch of text. The
  gloss returns it (`lang`, which `Utterance` already has).
- **How this person sounds in that language** belongs to the character.
  `cast.toml` lists each language they speak, with an accent for each:

```toml
[american]
languages = { en = "native, American", es = "fluent, American accent" }

[waitress]
languages = { es = "native, Spain", en = "Spanish accent" }
```

So the same Spanish sentence is read differently by the two of them, and a
character can be flawless in one language and halting in another. Fluency
belongs in the description, since a learner hesitates as well as
mispronounces.

**Speech the author has translated** is the case that hides. The words are
printed in English, but the character is speaking Spanish. "Hills Like
White Elephants" turns on it: the waitress's lines are printed in English,
and the girl has to ask what she said. The gloss marks such lines
`spoken_in = "es"` while `lang` stays `en`. They are read in English, in
the character's own voice.

Defaults, when the book doesn't say: a character speaks their first
language without a foreign accent, and any other language with the accent
of their first. The narrator reads foreign words as a well-read speaker of
the book's language would. An accent the book never mentions or implies is
left out, not guessed from a name.

The voice must stay the same person across languages. Kokoro breaks this:
it switches to another speaker for each language it was trained on
(`_TONGUES` in `kokoro.py`), so an American man ordering in Spanish would
become a Spanish woman. Fiction needs a setting, passed in by the type
so that Kokoro needn't know why, that makes it keep whichever
voice is reading, the character's or the solo narrator's, and change only
the phonemes, as it already does for Latin and Greek.

### What can be checked

| Claim | Check |
|---|---|
| The words are the author's | Nothing to check: the model never sends any |
| The speaker exists | The id must be in `cast.toml` |
| The speaker is right | Against an explicit tag where there is one. In a two-hander, against alternation |
| Unmarked words are speech at all | None per line; measured on the benchmarks |
| The language is right | By writing system where it differs (`LanguageTagger`); otherwise none per line |
| The accent is right | None. Read off `cast.toml` |
| The delivery is right | None. It is an interpretation |

A quoted piece with no label goes to the narrator, and `review.md` lists it
beside the lines whose speaker is unknown or isn't in the cast.

Two limits of cutting by code. A line that changes language in the middle
gets one language. In a book with no quotation marks the pieces are
sentences, so one holding both speech and narration ("Yeah, he said") goes
whole to whoever is labelled.

The last row departs from this project's rule that the model does only
checkable work, but not without precedent: `Glossator`'s digressions are
also the model's own judgement, bounded by a guard on the author's words.
The same bound applies here. A bad note costs a badly read line and never a
wrong word, and the notes sit in `redactions/` as plain text to be edited
or deleted.

## Architecture

```text
extraction   text with markers, and a table of what they point to  (shared)
parts        notes, citations, dialogue; later figures, equations  (shared)
types        monograph, fiction: how each part is performed        (separate)
script       words, speaker, direction, language, pause            (shared)
engines      Kokoro, Fish                                          (shared)
```

**Extraction** already works this way for footnotes: a `[^ref]` marker in
the text and an entry in a table. Scene breaks, figures and equations join
the same table, each entry with its kind and its original content. A marker
can sit in the middle of a sentence, which an equation needs. Extraction
looks for every kind in every book, whatever the type, and marks them
without judging them. A type with no use for one puts back what was
printed.

Scene breaks are found from printed ornaments, drawn rules and, in EPUBs,
layout: a gap followed by a paragraph without the usual indent, read from
the stylesheet. `extraction/gaps.py` lists what it misses.

Pictures in EPUBs are lifted out into the work dir's `figures/`, each once,
with the sentences it appears in. Someone who can see it, or a model,
writes what to say in its place or drops in a recording. A picture that is
only a divider is flagged as a scene break, by code or by hand. The answers
are spoken when the book is recited. Still to do: pictures in PDFs.

**A part** handles one kind of content: it interprets it, offers ways of
speaking it, checks the result and says what belongs in `review.md`. The
check belongs to the part because it differs: prose is compared with the
source, an equation spoken by fixed rules can be checked against those
rules, and a description of a diagram is interpretation. Parts know nothing
of types or of each other.

**A type** is a short recipe: which layers run and in what order, how each
part is performed, the variants, the model passes, the sections skipped by
default, the published `comment` tag and the default engine. The same part
can be performed in different ways. A monograph's footnote is respoken as
the lecturer's aside. A novel's is the author's prose, so it is read
verbatim, in the voice of whoever wrote it: the notes in _Pale Fire_ are a
character's. Types never import each other.

**Content with no part to speak it** is left out of the audio, except for
its caption, and listed in `review.md`. It is never read out as debris.

**Engines** see only the script. A type names its default and nothing more;
otherwise there would be a Kokoro per type.

**The interface** the verbs call is `kinds/base.py`. A `TextType` says
which scripts it can write, what it leaves unspoken and what the published
comment says. Its `job()` sets up one variant of one book, and the `Job`
says what it would cost before anything is spent, then redacts, then
reports. `kinds/monograph.py` is the example to follow. Fiction adds:

| Member | Purpose |
|---|---|
| `readings` | What can be recited, each with the variant it reads |
| `default_reading(...)` | The reading to use when none is asked for |
| `voices(...)` | Who speaks each part: the narrator for solo, `voices.toml` for cast |
| `engine` | The default reciter |

Monographs keep `book`, `glossed` and `verbatim`, each with one reading of
the same name, so their paths and flags stay as they are. Fiction writes
`book` and `glossed`, and reads them three ways (see Readings). On
`redact`, `--llm` means the type's billed variant, and `--verbatim-notes`
is refused for fiction. On `recite` and `publish`, `--variant` names the
reading.

**The type is chosen once**, with `extract --type fiction`, and recorded in
a small hand-editable file in the work dir. With no such file the type is
`monograph`, so existing work dirs need no change.

Keep it plain: parts are modules, a type is a module that calls them, and
the types are listed in one dictionary. No plugin system.

### Still tangled

| Where | Monograph knowledge in shared code |
|---|---|
| `Redact` controller | `--verbatim-notes` and `--interpret`, which mean nothing to fiction |
| `draft-classical`, `promote-classical` | Offered whatever the type |
| `estimate.py`, `providers.py` | Priced around `Glossator`; holds its response schema |
| `io.py`, `_extract_phase` | Write and count footnotes |

Out of `Glossator`, for sharing: the write-through cache, the kept rejects,
the usage counters and the spend gate. Every billed pass goes through the
existing estimate, `--budget` and confirmation. This can wait for fiction's
first billed pass, which will show what actually needs sharing.

### Script

`Utterance` gains `speaker`, `direction`, `spoken_in` and `pause`, all
optional. They describe a performance, not fiction: a Platonic dialogue
needs speakers too.

- Layers that rebuild an utterance field by field must carry the new ones
  over. `LanguageTagger`, `TongueInterpreter`, `Cantillator`, `Elocutor`,
  `SeamMender`, `NoteDropper` and `weave_utterance` all construct a fresh
  `Utterance`, so a line split for language would lose its speaker. Use
  `dataclasses.replace`.
- `io.py`'s reader must learn them before the writer does.
  `read_redactions` silently drops any block whose tag it doesn't match, so
  new tags would lose text. People edit these files, so accept the
  attributes in any order, and make an unknown one an error.
- Direction never goes in the text itself. Kokoro would read "[whisper]"
  aloud.
- `_signature` includes the new fields only when set, so existing audio
  isn't re-rendered, and by name, so that `speaker=es` and `spoken_in=es`
  don't hash alike.
- `pause` says how the utterance follows the one before it, when that isn't
  the usual gap. `_pause` sees two utterances and can't tell whether they
  share a paragraph, so a line and its "he said" would be 0.6 s apart.
  Equations will need it too: "a over b plus c" is ambiguous without one.
- Monographs have the same fault wherever `LanguageTagger` splits a
  paragraph: `temple_gates`' `book` has 238 changes of language between
  neighbouring utterances, each given the full paragraph pause. Fixing it
  changes monograph output, so it is a separate change.

### Layers and engines

**Layers that harm fiction.** Both were reproduced on made-up lines:

- `SeamMender` joins an interrupted line ("...you were—") to the next
  speaker's reply.
- `Elocutor` turns "Meet Ruth, 4 Elm Street" into "Meet Ruth four Elm
  Street". Fiction leaves it out.

Two more rest on a scholarly corpus. `LanguageTagger` takes Greek script
for Ancient Greek, where a novel means Modern. `TongueInterpreter` is left
out, since the gloss tags languages with the whole scene in view.

**Text expansion is shared; pronunciation belongs to the engine.** Numbers,
units and citations become plain words before any engine sees them. Units
are a gap for every engine: espeak gives Kokoro "five em-gee" for "5 mg",
and Fish's open code declares a `normalize` setting that nothing reads.
`lexicon.json` stays the common source and each reciter translates it,
reporting any entry it can't honour. Missing apostrophes can use the
existing `as` mechanism (`"cant": {"as": "can't"}`).

**Kokoro's settings move to Kokoro.** `Cantillator` writes breath commas
into the shared script at a length tuned to Kokoro, so every engine
inherits them. Fiction leaves the layer out and Kokoro applies the same
pointing itself. The monograph has to keep the layer, or its files and
audio signatures would all change. Kokoro can still point everything it is
given: a second pass over all 7,201 utterances redacted so far changed
none.

**`Reciter` takes one utterance at a time.** Passages holding several
speakers were planned for Fish, and are what made it drop lines.

## The Fish reciter

| | Drama 3 | S2-Pro |
|---|---|---|
| Exact pronunciation | IPA, or Arpabet | Arpabet only: English sounds |
| Direction | Free-form tags in square brackets | Same |
| Official memory requirement | 48 GB | 24 GB |
| On an 8 GB card | Possibly, through `audio.cpp`'s disk-backed experts; 16-24 GB files | 4-bit version reported at about 5.3 GB |
| Licence | Commercial use free under USD 500,000 revenue; no hosted service | Non-commercial only |

Drama 3 is the target; S2-Pro is the fallback. Read both licences in full
before shipping this. Both run in a separate process, since neither belongs
in this project's Python environment.

### What the trial found

"Hills Like White Elephants" and 17 names from the corpus, on 2026-12-25,
with `drama3-small`: somebody else's cut-down Drama 3, made for English and
Japanese, 9.74 GiB. The full one, tried the next day with its experts
squeezed to Q2_K (15.88 GiB), sounded much better, above all in French, and
is now the default. It fits in 8 GB with 12 experts of each layer kept on
the card.

- **It runs in 8 GB,** the small model at about the speed of speech and the full
  one taking nearly twice as long, peaking near 7.3 GB.
  That takes three settings: experts pinned in RAM, and the codec both
  encoding and decoding in pieces. Building against CUDA 13.5 instead of
  12.9 made no difference to speed.
- **One speaker per request.** Given several, it dropped whole turns: 13 to
  23% of the words. Given one, one word in 322. New seeds and the model
  maker's own sampling settings didn't cure it.
- **Delivery notes are off by default** (`--notes`). In a blind comparison
  one listener found the readings with and without them very similar, and
  the plain text read remarkably well. One listener, one story: this is a
  default, not a verdict.
- **Arpabet, not IPA,** though neither holds a name perfectly steady: right
  all three times for 7 names of 17, against 4 with IPA, 6 from the plain
  spelling and 11 for Kokoro, going by a transcriber's spellings. The
  listener thought it better than most English speakers would manage.
- **Short tags come out too quiet.** "the girl said", sent alone, is read 2
  to 5 dB low, and the narrator's previous audio as context didn't help. The
  reciter brings them up to the voice's usual level.
- **The clip decides the accent.** A French clip gives good French, and
  English with a French accent. For someone fluent in two languages, one clip
  holding both, joined by a short gap, with both texts, sounded better than a
  clip for each. A language missing from the clip still comes out, but with
  an accent that varies from take to take.
- **The best voices for two languages are people who recorded in both.**
  `find-readers` looks for them; there are dozens in French alone.
- **Labels and transcribers can't judge an accent.** Clips are chosen by ear,
  with `audition`, and what the listener says is kept for every later book.
- **The sample matters as much as the reader.** One man mangled Paris street
  names from one 14-second French sample and read them like a native from
  another. Try several before giving up on a voice.
- **Foreign words in an English sentence** come out well only if the clip has
  that language. Failing that, Arpabet was more dependable than cutting in
  words recorded separately, or having the model reread the line after
  hearing them (`previous_takes`), which copied the cut's bad timing about
  half the time. With a good clip none of it was needed. "Pernod" still
  is spelt out for everyone: even a French clip gave it a hard "d".
- Not tried: regional accents over a full page.

**Voices** are each cloned from a short reference clip, and the accent
comes mostly from the clip. Clips have three sources:

1. **Collections recorded for speech research**, which is where casting
   looks by default:

    - VCTK (CC BY 4.0): 110 English speakers with various accents, made for
      voice cloning.
    - `english_dialects` (CC BY-SA 4.0): Irish, Scottish, Welsh, Northern,
      Midlands and Southern British.
    - GLOBE (CC0): a much larger and more varied set.
    - LibriTTS-R (CC BY 4.0): about 2,400 volunteers reading novels aloud,
      mostly American. The one `draft-voices` uses, because the others are
      people reading out unrelated sentences and the model may copy that
      too.

   All but GLOBE require attribution. None has been checked for American
   regional accents such as Appalachian.

2. **A clip the user supplies.** Any voice can be named for the narrator or
   for a character, in `voices.toml`, with the path to a clip and its
   transcript. Lecturer uses it as given. What an engine's licence allows
   is for the user to weigh, and Drama 3's restricts imitating identifiable
   people, living or dead, without permission.

3. **A designed voice.** Qwen3-TTS can make one from a description, for a
   character nothing else fits.

Casting picks the nearest accent it has and gives the reader's accent in
`voices.toml`. A mild accent is better than a caricature.

The `comment` tag on published files says the book is read "in the author's
own voice". With a cloned voice that would read as a claim that the person
recorded it, so fiction's tag says the voices are synthetic.

**The model is to be downloaded on first use, after asking.** (`just fish`
does this, from a checkout; `recite` only says where it expects
the file and stops.) Lecturer never
ships it: like Kokoro's files, it goes straight from its publisher to the
user's machine. Unlike Kokoro's, it carries real restrictions and is a
16-24 GB download, so the first run states the size, the licence's main
limits (no imitating real people without permission, no hosted service) and
a link to the full terms, then asks. `--yes` answers it for scripts, and a
non-interactive run without `--yes` stops, the same as the spend gate on
`redact --llm`.

- Pin an exact revision and verify a checksum. The smaller GGUF files are
  conversions published by third parties, so link to Fish Audio's own
  licence rather than relying on the copy beside them.
- Show "Built with Fish Audio" in the README once this ships, as the
  licence asks of products that use the model.
- Before release, ask Fish Audio whether a free tool that people run
  themselves counts as a "Hosted Service". The definition also names
  software kits and applications for text-to-speech.

**Fish samples its audio.** Unlike Kokoro it can skip, repeat or garble
words, and can say a name differently from one passage to the next. So:

- Passages of at most 300 characters, cut at sentence ends. This is the
  maximum Fish's own service uses.
- **A check on each take:** one that is much too short or long for its
  letters, holds a long silence, or is much quieter than its voice usually
  is gets retaken with a new seed. After four takes the best is used, and
  the line goes into `audio/<reading>/review.md`.
- Audio and seed kept per passage in `audio/takes/`, so that one bad line
  doesn't cost a whole section.

The length check misses single dropped or swapped words. Transcribe the
test pages once with a speech recogniser to count those. Add transcription
to the pipeline only if the count warrants it.

## Phases

The monograph already sits behind `kinds/`, with its output unchanged, so
phase 1 starts from there.

1. **The boundary.** No LLM and no new engine. Compare monographs with a
   regression baseline throughout (see Reference). It only shows that they
   still come out the same. Fiction has nothing to be compared with yet,
   and builds its own from the benchmarks.

    1. Done: extend the script format.
    2. Done: generalise the marker table, holding footnotes and scene
       breaks.
    3. Done: add `fiction` with only its `book` variant.

   Done when monographs redact to identical files, and step 3 needed no
   edit to monograph code and no branch on the type in shared code. If it
   did, the boundary is in the wrong place. Before settling the interface,
   trace a page of _Flatland_ with a diagram, and one with an equation from
   any technical book, through it on paper.

2. **Survey, gloss, score.** PDNC's text of _Pooh_ matches our EPUB closely
   and _The Sun Also Rises_ looks close, so those are scored from the
   EPUBs, with no `.txt` extractor.
   "Hills Like White Elephants" first: check the turns, and read the
   delivery notes on the page before any audio exists. If they aren't what
   a good director would say, no speech engine will rescue them. Then score
   the speakers of _The Sun Also Rises_, as printed and with its quotation
   marks stripped.

3. **Fish trial.** "Hills Like White Elephants", by the three-way blind
   test above. Also about 20 hard words from the corpus, each in three
   different sentences, through Kokoro and Drama 3. It answers whether
   Drama 3 runs in 8 GB, whether it can act on notes like these, whether
   IPA holds a name steady, and how often words are skipped. If it fails,
   repeat with S2-Pro. Include two or three regional accents from the voice
   collections over a full page, to hear whether they drift.

4. **Fish reciter and casting.** _The Sun Also Rises_ end to end, solo and
   cast, to hear whether the suggested reading is the better one. Then
   _Winnie-the-Pooh_, where the casting is the test. Then _Flatland_, which
   needs extraction to mark figures.

5. **The exam.** _Stella Maris_, then Welsh.

Kokoro can speak the speaker half at any point after phase 2, which is
enough to hear a wrong attribution but not to judge delivery. That takes
the cast reading: in solo, a wrong speaker is hard to hear.

## Non-goals

- No automatic merging of characters who may be the same person.
- No spoken equations or described diagrams yet. They have a place in the
  design and are listed for review until something can speak them.
- No hosted service. The Drama 3 licence excludes it.
- No committed benchmark text. McCarthy and Welsh are in copyright, and so
  may some PDNC novels be; labels are stored as offsets in a gitignored
  work dir. Audio is shared only from a novel confirmed to be in the public
  domain.

## Reference

Everything looked up while scoping this, so that it needn't be found again.
Read on 2026-12-24; these projects move quickly, so check before relying on
a detail.

### Script format

A proposal, extending the tag line `io.py` reads today. `direction` is free
text, so it gets its own line rather than a place inside the tag:

```text
[body speaker=girl]
direction: she already knows the answer
What did she say?

[body speaker=american lang=es]
Dos cervezas

[body speaker=waitress spoken_in=es]
Big ones?

[body pause=short]
the woman asked.
```

No `speaker` means the narrator, so existing files stay valid. `direction:`
counts only on the line straight after the tag; no utterance redacted so
far begins with that word.

### Monograph regression baseline

The `redactions/` already on disk won't do: some date from July and August
2026, and the redaction code has changed since, so a diff would show old
changes along with new ones. Instead, copy all eight work dirs to scratch,
redact `book` and `verbatim` there with the code as it stands before phase
1, and keep the result. After each step, do the same with the new code and
`diff -r` the two. Leave out `glossed` unless its cache is complete, since
a re-run would bill for the missing paragraphs. Use the same shared sigla
canon for both runs.

### Fish syntax

- **Speakers:** `<|speaker:0|>` before each turn, numbered in the order the
  reference clips are given.
- **Pronunciation** (in the lexicon as `ipa`, turned into Arpabet by
  `recitation/arpabet.py`): `<|phoneme_start|>EH1 N JH AH0 N IH1 R<|phoneme_end|>`
  replaces one word, with its punctuation outside the tags. Drama 3 also
  takes IPA there: `<|phoneme_start|>ˈɛndʒəˈnɪr<|phoneme_end|>`.
- **Direction:** `[whispering]`, `[warm and happy]` before the words
  affected. Drama 3 also takes paired tags around them:
  `<whisper>Go on without me.</whisper>`.

### Running Drama 3 in 8 GB

`audio.cpp` runs both models. Its smallest file for the full Drama 3 model,
`drama-3-backbone-8bit-experts-Q2_K.gguf`, is 15.88 GiB. The minimum-memory
settings from its guide:

```text
--session-option moe_disk_experts=true
--session-option moe_expert_cache_size=8
--session-option moe_cpu_expert_layers=0
```

Add `moe_pin_experts=true` to hold the experts in RAM instead of reading
them from disk, if there is enough. A `drama3-small` conversion also exists
and has not been looked at. The runner passes phoneme tags through to the
model for both, going by its tokenizer code; that is untested.

### Engines considered

| Engine | Why not |
|---|---|
| IndexTTS-2.5 | Clones a voice and separates it from emotion, in about 6 GB, but emotion is eight fixed levels. The next choice if Fish fails |
| CosyVoice3 | Clones and takes instructions, Apache licence, but its built-in instructions are few: loud, soft, fast, slow, happy, sad, angry |
| Qwen3-TTS 1.7B | Cloning and direction are in separate models. Useful for designing voices |
| Higgs Audio v3 | Non-commercial licence |
| DramaBox | About 24 GB, and no longer maintained |

### Sources

- Fish:
  [code and Drama 3 licence](https://github.com/fishaudio/fish-speech),
  [phoneme tags](https://docs.fish.audio/developer-guide/core-features/fine-grained-control/english.md),
  [directing Drama 3](https://docs.fish.audio/features/text-to-speech/drama-3.md),
  [S2-Pro licence](https://huggingface.co/fishaudio/s2-pro/blob/main/LICENSE.md)
- Runner: [audio.cpp](https://github.com/0xShug0/audio.cpp), with
  `docs/models/fish_drama3.md` and `docs/models/fish_audio.md`
- Model files: [Drama 3](https://huggingface.co/Jmica/Drama-3-GGUF),
  [S2-Pro, 4-bit](https://huggingface.co/abhinand/Fish-Audio-S2-Pro-Q4_K-GGUF-audiocpp)
- Voices: [VCTK](https://datashare.ed.ac.uk/handle/10283/3443),
  [english_dialects](https://huggingface.co/datasets/ylacombe/english_dialects),
  [GLOBE](https://huggingface.co/datasets/MushanW/GLOBE_V3)
- Other engines:
  [IndexTTS-2.5](https://huggingface.co/IndexTeam/IndexTTS-2.5),
  [CosyVoice3](https://huggingface.co/FunAudioLLM/Fun-CosyVoice3-0.5B-2512),
  [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS)
- Benchmark:
  [PDNC](https://github.com/Priya22/project-dialogism-novel-corpus), novels
  under `data/`, among them `TheSunAlsoRises` and `WinnieThePooh`. Each
  folder holds `novel_text.txt` beside the two CSV files.
- "Hills Like White Elephants" is in Hemingway's _Men Without Women_.

## Open questions

1. **Can Fish act on a sentence of direction,** or does the reciter have to
   boil it down to a word or two? Its documentation lists short tags and
   says free-form ones work.
2. **Is the narrator of _Pooh_ a character?** He tells the stories to
   Christopher Robin and talks with him, but takes no part in them. A true
   first-person narrator is settled: see Readings.
3. **Can any available voice carry Scots?** Untested. The accent could come
   from the reference clip, the spelling, or IPA.
4. **What speaker accuracy is good enough?** Set it after the first PDNC
   score, by listening to how disruptive the errors are.
5. **Thoughts and quoted letters:** the character's voice or the
   narrator's?
6. **Can Fish hold one voice across languages, and be told which accent to
   use?** Its documented `language` setting affects how numbers are spelled
   out, not the accent. A cloned voice may carry its own accent into every
   language, which is right for the American's Spanish and wrong for a true
   bilingual. A second reference clip per language is the likely answer.
   Add a Spanish line, read both ways, to the Fish trial.
7. **Should translated speech carry an accent?** The spec says no: a
   Spaniard speaking Spanish to a Spaniard has none. Some audiobooks do it
   anyway, to remind the listener whose language it is.
8. **Books not written in English.** `Utterance.lang` defaults to `en`
   throughout, and the redactional layers assume it. Out of scope until
   there is a book to force it.
9. **Should figures reach the listener?** The output is audio only today. A
   technical book may want its figures published alongside.
