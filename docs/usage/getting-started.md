# Getting started

Lecturer turns an ebook into an audiobook. This page goes from nothing
installed to a finished file you can put on a phone. Everything on it is
free, except where it says otherwise.

When you have made one book this way, go on to the page for your kind of
book:

- [Scholarly books](monographs.md), with footnotes and citations.
- [Novels and stories](fiction.md).
- [Casting voices](casting.md), for a novel read by a full cast.

## What you need

- A book, as an EPUB or a PDF. An EPUB usually has clearer chapters and a
  cover. A PDF must contain real text, not only photographs of pages.
- [uv](https://docs.astral.sh/uv/), which installs Python and everything
  else Lecturer is made of.
- [just](https://just.systems/), which runs the setup.
- ffmpeg, which makes the finished audio files.
- An internet connection for the setup and for the first recording, which
  downloads the voice.

If you use Nix, `nix develop` in Lecturer's folder provides uv, just and
ffmpeg. With direnv as well, `direnv allow` does that every time you enter
the folder.

## Set it up

Get a copy of Lecturer and go into its folder:

```sh
git clone https://github.com/serverplumber/lecturer.git
```

```sh
cd lecturer
```

Then run the setup, once:

```sh
just setup
```

This installs what Lecturer needs into the folder `.venv`, and makes a
settings file called `lecturer.conf`.

To have the command `lecturer` available, activate that folder. In fish:

```fish
source .venv/bin/activate.fish
```

In bash:

```bash
source .venv/bin/activate
```

Do this in each new terminal, unless direnv does it for you. Check that it
works:

```sh
lecturer --help
```

That lists every verb. Each verb has its own help too, for example
`lecturer recite --help`.

## The settings file

`lecturer.conf` is plain text, and you don't need to change it for your
first book. Its settings are for people who have gone further: where shared
citation abbreviations are kept, where readers you like are kept, and where
to find Fish, the second voice engine. The last two are explained in
[Casting voices](casting.md). Running `just setup` again never overwrites
your copy.

Run Lecturer from its own folder. A setting such as `./elocution` is looked
for in whatever folder you are in.

## Make your first book

There are four steps: extract the text, turn it into a script, recite the
script, and publish the recording. After the first, one command does the
rest.

Extract the text. Put quotation marks around the book's path if it has
spaces in it:

```sh
lecturer extract -o my_book "/path/to/My Book.epub"
```

This makes a folder called `my_book`, the book's work dir, and copies the
book into it. Everything about this book stays there. Every later command
names it with `-o my_book`.

If the book is a novel, say so at this step. It is remembered:

```sh
lecturer extract --type fiction -o my_novel "/path/to/My Novel.epub"
```

Lecturer finishes by saying how many sections and footnotes it found. A
section is usually a chapter. If there are far too few, or none, see
"When something goes wrong", at the end of this page.

Now do the rest:

```sh
lecturer -o my_book
```

The first time, this downloads the voice. Recording takes roughly a quarter
as long as the finished audio lasts, so a ten-hour book takes a few hours.
A line appears as each section is finished. You can stop it with Control
and C: finished sections are kept, and the same command carries on from
there.

The result is `my_book/audio/book/my_book_book.m4b`. The first `my_book` is
your work dir's name, and `book` is the plain reading.

## Try one chapter first

To hear a chapter before recording the whole book, do this instead of the
last command:

```sh
lecturer recite -o my_book --sections "Introduction"
```

This records only the sections with "Introduction" in their titles. Upper
and lower case don't matter. The recording is a `.wav` file in
`my_book/audio/book/`. If you like it, run `lecturer -o my_book` for the
rest.

Without `--sections`, parts that nobody wants to hear are left out. For a
scholarly book these include the front matter, bibliography and index.

## The four steps by themselves

The same work, one step at a time. All four are free as written here:

- `lecturer extract -o my_book "/path/to/My Book.epub"` reads the book.
- `lecturer redact -o my_book` writes the script.
- `lecturer recite -o my_book` records it.
- `lecturer publish -o my_book` makes the finished files.

You can stop between steps to check or change something. If you ask for a
step too early, Lecturer does the free ones before it, but never one that
costs money.

## What is in the work dir

These files are yours to change:

- `metadata.toml`: the title, author and so on, shown by audiobook players.
- `cover.jpg` or `cover.png`: the cover.
- `lexicon.json`: how to pronounce particular words. It appears only if
  something needed an entry. [Scholarly books](monographs.md) explains it.
- `redactions/book/`: the script, one text file per section. You may
  correct it, but making the script again replaces your corrections.

These are made for you, and changing them does no good:

- `working_text`: a link to the copy of your book.
- `sections/`: the text as extracted, with footnotes in files of their own.
  It is there to read. The script is made from the book itself, so changes
  here are ignored.
- `audio/book/`: the recordings and the finished files.
- `type.toml`: whether it is a monograph or fiction, if you said.

`redactions/book/review.md` lists places in the script worth checking.
A book with pictures also has a `figures/` folder, which matters only for
[fiction](fiction.md). Other files appear when you use the paid features.
Keep any whose name ends in `_cache.json`: they save you from paying twice.

## Correct the title, author and year

Extracting writes what the ebook says about itself in
`my_book/metadata.toml`. It is often incomplete, and the year is often the
year the ebook was made. Open the file in any text editor. It has five
entries:

```toml
title = "My Book"
author = "Ada Example"
year = "1987"
publisher = "Example Press"
comment = ""
```

Keep the quotation marks. Leave an entry as `""` if you don't know it.
`comment` is for your own words, such as a prize the book won. Write it as a
full sentence, because it is also read aloud. Then publish again:

```sh
lecturer publish -o my_book
```

The recordings get the new tags without being made again, so this is quick
and free.

## The opening credits

Before the book starts, the narrator says what it is, from the same file:

> My Book, by Ada Example, was published by Example Press in 1987. This is a
> reading by Lecturer, using Kokoro to recite.

Your `comment` comes between the two. If a model worked on the script, that is
said too. After changing `metadata.toml`, run `recite` and then `publish`,
with the options you used before. Only the opening is recorded again.

## Add or change the cover

An EPUB's own cover is saved for you. A PDF's never is. To use another
picture, copy it into the work dir with the name `cover` and its usual
ending, such as `cover.png` or `cover.webp`. Then publish again,
with the same command.

You needn't delete the ebook's cover: a picture you add is used in
preference. If you add several, the newest is used, and Lecturer says
which. Anything other than a JPEG or PNG needs ffmpeg.

## Listen to it

Publishing puts these in `my_book/audio/book/`:

- `my_book_book.m4b`: the whole audiobook in one file, with chapters, tags
  and cover. This is the one to copy to a phone or an audiobook player.
- One `.m4a` file per section, also with tags and cover. Some players can't
  open an `.m4b`, or can't find the chapters in it. Give those these files.
- `my_book_book.m3u`: a playlist of the `.m4a` files. Keep it in the same
  folder as them.

The `.wav` files there are the original recordings, about ten times the
size of the `.m4a` ones. Keep them while you may still change the book.
Without them, publishing has nothing to work from.

## Running a step again

- `extract` replaces the text in `sections/`. It leaves your
  `metadata.toml` and cover alone.
- `redact` writes the script afresh. Corrections you made to it by hand are
  lost.
- `recite` records only sections whose script, voice, speed or
  pronunciations have changed. The rest are kept.
- `publish` converts only new recordings, and updates tags and cover.

`lecturer -o my_book` does all four, always with the default voice and the
plain script. So it is right for a first run, or to carry on after
stopping. But once you have corrected the script by hand or chosen another
voice, use `recite` and `publish` instead. Otherwise it undoes the
corrections and records the book again in the default voice.

Giving `extract` a different book for the same work dir makes Lecturer ask
`take it from the top? [y/N]`. Answering `y` removes the old book's text,
scripts, audio, tags and cover. It is safer to use a new name after `-o`.

## Paid features, and the key they need

You can skip this until you want a model to help. Nothing above needs a
key or an account.

These cost money each time they do new work:

- `redact` with `--llm` or `--interpret`
- `draft-cast` and `draft-figures`, for fiction
- `draft-lexicon` and `draft-classical`

`redact --llm`, `draft-cast` and `draft-figures` first tell you what they
can about the cost, and ask. The others start without asking.
`estimate-gloss` is free, but needs the key as well.

They use Anthropic's models unless told otherwise. You need an account with
credit, and a key made in Anthropic's Console. In fish, with your own key:

```fish
set -gx ANTHROPIC_API_KEY "your-key"
```

In bash:

```bash
export ANTHROPIC_API_KEY="your-key"
```

This lasts until you close the terminal. Treat the key like a password. If
you have Anthropic's `ant` program, `ant auth login` works instead of a
key.

For OpenAI's models, set `OPENAI_API_KEY` the same way and add
`--provider openai` to the command.

## Check what you have spent

This is free, and needs no key:

```sh
lecturer credits
```

It lists what each book has cost at Anthropic, by Lecturer's own count,
over all your books. OpenAI's models aren't counted.

It can also tell you roughly what is left. Lecturer can't look up your
balance, so read it in Anthropic's Console, under Plans & Billing, and
enter it:

```sh
lecturer credits --balance 20
```

From then on, `lecturer credits` says what the balance should be now. Enter
the balance again whenever you like, and it says whether the two agree. If
you buy credit, enter that first:

```sh
lecturer credits --added 10
```

## When something goes wrong

**The command `lecturer` isn't found.** Activate `.venv` again, as in "Set
it up".

**`no such document`.** The path to the book is wrong, or has spaces and no
quotation marks.

**`no working_text in my_book`.** That folder isn't a work dir yet. Check
the name after `-o` and the folder you are in, or run `extract` first.

**`no extractor for .mobi; nothing extracted`**, or some other ending. Only
EPUB and PDF can be read. Convert the book to EPUB first.

**`File is not a zip file`**, at the end of a long error. The EPUB is
damaged, or isn't really an EPUB. Get another copy.

**`extracted 0 sections`, or a script with nothing in it.** The PDF is
probably photographs of pages. Use an EPUB, or a PDF whose text can be
selected and copied.

**A warning that footnote anchors don't pair with the notes.** Lecturer
couldn't match this PDF's notes to its text, so it left them out. This is
common with scanned books. The rest of the text is still used.

**`publishing needs ffmpeg`.** Install ffmpeg, then run `publish` again.
Nothing is recorded again.

**`nothing to publish: no recited sections found`.** Nothing has been
recorded for the sections you asked for. If you used `--sections`, check
the titles: each file in `redactions/book/` has its title on its first
line.

**`no such entry`, or `should be text in quotes`.** There is a slip in
`metadata.toml`. The message names the entry.

**`no glossed redactions in my_book`.** You asked for a reading that has to
be paid for first. See [Scholarly books](monographs.md) or
[Novels and stories](fiction.md).

**`no Anthropic credentials`, or `can't resolve ... to a version`.** The
key isn't set in this terminal, or isn't right.
