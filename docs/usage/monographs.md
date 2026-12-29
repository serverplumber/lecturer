# Making an audiobook of a scholarly book

This page is about monographs: books with footnotes, citations and a
bibliography. It assumes you have already run `extract`, as described in
[getting started](getting-started.md). Novels have
[their own page](fiction.md).

The examples use a work dir called `my_book`.

## Choose a variant

There are three ways to treat the footnotes. Each has its own script and its
own audio, so you can make more than one and keep them all.

- `book` leaves the notes out. It is the default and is free.
- `glossed` has a model retell the notes that say something, as asides in
  the author's voice, and drop the ones that only name a source. This costs
  money.
- `verbatim` reads every note out in full, at the end of the sentence it
  belongs to. It is free, but unpleasant to listen to. Use it to check the
  notes.

In all three the author's own sentences are kept, and citations are spoken
the way a lecturer would say them: "1 Cor 2:10" becomes "First Corinthians
two, ten".

If you are unsure, start with `book`. It shows you, for nothing, whether the
text and the voice are right.

## Make the script for book or verbatim

This is free:

```sh
lecturer redact -o my_book
```

For every note read out, also free:

```sh
lecturer redact -o my_book --verbatim-notes
```

The script goes into `redactions/book/` or `redactions/verbatim/`, one text
file per section. The notes left out of `book` are kept beside it, in files
ending in `.unwoven.txt`.

## Find out what glossing would cost

This is free, but it needs your Anthropic credentials:

```sh
lecturer estimate-gloss -o my_book
```

It says how many paragraphs with notes are left to gloss and what they
should cost. The size of the answers is judged from earlier runs on this
book, or failing that on your other books. With no earlier runs at all it
prices only the reading, and says that this is not the full number.

If the book has no `synopsis.txt`, drafting one is an extra charge. The
estimate gives it separately, and it is not in the total.

Leave out `--sections` here and on `redact --llm`: a monograph can't be
glossed in part yet.

## Gloss the notes

This costs money:

```sh
lecturer redact -o my_book --llm
```

It prints the same estimate, then asks:

```text
Proceed with this spend? [y/N]
```

Type `y` and Enter to go on. Anything else stops it before anything is
spent. If there is nothing left to pay for, it doesn't ask.

To set a limit in dollars:

```sh
lecturer redact -o my_book --llm --budget 10
```

This refuses to start if the estimate is over the limit. When part of the
cost is unknown, only the known part is checked. The limit is compared with
the estimate, and doesn't stop a run that turns out dearer than expected.

`--yes` answers the question for you, for use in scripts. It does not
override `--budget`.

At the end it reports the real cost of the glossing. That figure leaves out
the synopsis; `lecturer credits`, described in
[getting started](getting-started.md), counts every call.

If the run stops with `redaction failed`, run the same command again.
Finished paragraphs are saved as it goes and are not paid for twice.

### Using another model

`--model` names a different model. `--provider openai` uses OpenAI, and with
`--base-url` a model on your own machine. With that provider nothing can be
priced in advance: `estimate-gloss` and `--budget` both refuse, and
`redact --llm` says only how many paragraphs it will send before asking.

## Check the synopsis

The first glossing run writes `synopsis.txt`, a short account of the book
that is sent with every paragraph. It is never rewritten, so you can correct
it. You can also write the file yourself before the first run, which saves
the charge for drafting it.

Changing the synopsis affects only paragraphs glossed after that. Deleting
it means paying for a new one on the next `redact --llm`.

## Read review.md

Each `redact` writes `review.md` beside the script, for example
`redactions/glossed/review.md`. It lists places to look at, or says
`Nothing to review`. There can be two lists in it.

### Citations that weren't converted

The heading ends `citation-shaped span(s) Elocutor didn't convert`. Each
entry gives the section, the place, the abbreviation, and the words around
it. These are often a misprint or a scanning error, such as a missing space.

- If the place is a `footnote`, that note isn't in the script, so there is
  nothing to fix.
- If it is a `paragraph`, search the section's script file for the words
  quoted. If they would sound wrong, correct them there by hand. The
  paragraph number is only a guide, because the script may divide the
  paragraph further.

Only abbreviations Lecturer knows are listed. One it has never heard of is
simply read as printed. See "Teach it an abbreviation" below.

### Paragraphs reverted to verbatim weaving

These appear only for `glossed`. The model's answer was unusable, or it
changed the author's words, so the answer was refused. The paragraph is
complete, but its notes are read out in full, as in `verbatim`. You can:

- Leave it, if the notes are short.
- Run `lecturer redact -o my_book --llm` again. Only the refused paragraphs
  are sent, but they are paid for again, each time.
- Fix it by hand in the script. Refused answers that changed the author's
  words are kept in `gloss_rejects.json`, where you may find a good retelling
  to copy.

## Edit the script by hand

Each script file starts with a `[section]` line. After it come passages
separated by blank lines, each with a tag on the line before it: `[body]` for
the author's text, `[digression]` for a note.

```text
[section] The Harbour Cults

[body]
The oldest shrine stood outside the walls.

[digression]
Nobody has found it, I should say.
```

Keep the tags and the blank lines. To drop a note, delete its tag and its
text.

Do this last. Running `redact` again replaces the files, and your changes
with them. So does `lecturer -o my_book` with no verb, for the `book`
variant.

## What is paid for only once

- Glosses are kept in `gloss_cache.json`. A second `redact --llm` sends only
  paragraphs that are new, changed or refused.
- A newer version of the same model reuses them. A different sort of model,
  such as Sonnet in place of Opus, starts again. You are warned first, in a
  message that says the paragraphs will be `re-sent and re-billed`.
- Reciting and publishing are free, however often you repeat them.

If you delete `gloss_cache.json`, the whole book must be paid for again.

## Mark foreign words

This costs money, and it does not ask first or show an estimate:

```sh
lecturer redact -o my_book --interpret
```

Greek and other scripts are recognised for free. `--interpret` has a cheaper
model find foreign words in the Latin alphabet too, so that French is read as
French. Its answers are kept in `tongue_cache.json`. Give the option every
time you redact, or the marks are lost; it can be combined with `--llm`.

Kokoro speaks Italian, French, Spanish, Portuguese, Hindi, Latin and Greek.
Passages marked as anything else, German and Hebrew included, are left out,
and `recite` counts them after `left unspoken`. To have a German one read as
if it were English, remove `lang=de` from its tag, so that `[body lang=de]`
becomes `[body]`.

## Correct pronunciations

`lexicon.json` in the work dir says how words are pronounced. You can write
it yourself, for free:

```json
{
 "Josephus": {"as": "Yosephus"},
 "Zeitgeist": {"lang": "de"},
 "Mani": {"ipa": "mˈɑːni"}
}
```

Use one of these for each word:

- `as` spells it the way it sounds in English. Greek letters also work, and
  are read as Greek.
- `lang` reads the word by another language's rules, such as `la`, `it`,
  `fr`, `de` or `grc`. This works for German, unlike a marked passage.
- `ipa` gives the exact sounds. Put the stress mark right before the vowel,
  not before the syllable as dictionaries do.

Capitals must match, and only whole words count. Put a comma between
entries, but not after the last. After a change, run `recite` again: only
the sections that use the word are redone.

`redact` adds entries of its own for forms such as 3². Where it can't tell
the meaning, the entry has a `note` and no reading, and `redact` warns that
some forms `have no reading yet`. Add an `as` to settle it.

### Have a model suggest entries

This costs money, and it does not ask first or show an estimate:

```sh
lecturer draft-lexicon -o my_book
```

A cheaper model reads the script and lists words likely to be mispronounced,
the most frequent first. Add `--variant glossed` to use that script. Your own
entries are never changed. The suggestions are only guesses, so listen, and
correct or delete them. Each run reads the whole script again and is paid
for again.

## Teach it an abbreviation

Lecturer knows the usual abbreviations for the Bible, Plato, Josephus, Philo
and several others. For other ancient works, add entries to
`classical_sigla.toml` in the work dir, at the top of the file:

```toml
"Ner." = {spoken = "Nero"}
```

Then run `redact` again to use it. For `glossed` that means `--llm` again,
which costs nothing unless some paragraphs are still waiting or were refused.

A model can suggest entries from the book's notes. This costs money, and it
does not ask first:

```sh
lecturer draft-classical -o my_book
```

To use this book's entries for every book, which is free:

```sh
lecturer promote-classical -o my_book
```

[Growing the classical sigla table](../classical-sigla.md) explains both,
and what to do about entries it leaves unfinished.

## Choose a voice and speed

Reciting is free and runs on your own machine. The first time, it downloads
the voice model. It speaks roughly four times faster than you would listen.

Try a voice on one section first:

```sh
lecturer recite -o my_book --sections "introduction" --voice bf_emma
```

`--sections` matches any part of a title, and ignores capitals. The titles
are on the first line of each script file.

Voices starting `af_` and `am_` are American, women and men; `bf_` and `bm_`
are British, for example `bf_alice`, `bf_emma`, `bm_daniel` and `bm_george`.
The default is a blend, `af_kore+af_aoede`. You can weight a
blend: `af_kore:2+af_aoede:1`. Of the American women, `af_aoede`,
`af_jessica`, `af_kore` and `af_river` read this kind of prose cleanly, while
`af_heart` and `af_bella` put abrupt pauses before words starting with a
vowel.

`--speed` takes a number from 0.5 to 2.0, and 1.0 is normal.

Then recite the whole book with the same choices:

```sh
lecturer recite -o my_book --variant glossed --voice bf_emma --speed 1.1
```

Repeat the voice and speed every time. If you leave them out, the default
voice replaces what you had.

Sections that are all apparatus, such as the contents, bibliography and
index, are skipped. `--sections .` recites everything.

If it says `no glossed redactions`, run `redact --llm` first. `book` and
`verbatim` scripts are made for you if they are missing.

## Publish the variant you chose

This is free:

```sh
lecturer publish -o my_book --variant glossed
```

The files go into `audio/glossed/`, including `my_book_glossed.m4b` if
ffmpeg is installed. The title of that one ends in "(glossed)", so that you
can tell it from the plain reading. Leave out `--variant` for `book`.

`publish` uses the sections that have been recited. If you have only made a
sample, you get only the sample, so recite the whole book first. If you
recited sections that are normally skipped, give `publish` the same
`--sections`.

[Getting started](getting-started.md) covers the tags and the cover.
