# Novels and stories

This page takes a novel from ebook to audiobook, read by one narrator or by
a full cast. Installing Lecturer, setting up an API key and correcting the
title and cover are in [getting-started.md](getting-started.md). Finding
voices for the characters is in [casting.md](casting.md).

The examples use a made-up novel, `my_novel.epub`, and keep its files in a
folder called `my_novel`, the work dir. All files named below are in it.

## Tell Lecturer it is fiction

```sh
lecturer extract my_novel.epub -o my_novel --type fiction
```

This is free. It splits the book into sections and lays out its pictures.
The type is remembered, so you give it only once. If you forgot it, run
this, which doesn't need the book again:

```sh
lecturer extract -o my_novel --type fiction
```

If it then warns that the scripts were made for another kind of text, run
`lecturer redact -o my_novel` to replace them.

Fiction is read as printed, with a long pause at each change of scene, and
footnotes read where they stand. The cover, title page, contents, copyright
page, acknowledgements and advertisements for other books are not read.

## Hear it read by one narrator, for free

```sh
lecturer -o my_novel
```

This makes the whole audiobook with the Kokoro voice. No model is asked
anything and nothing is billed. The result is in `my_novel/audio/book/`.
Kokoro reads roughly four times as fast as you would listen.

If that is all you want, you can stop here, unless the book has pictures.

## Draft the cast

To have the characters speak in their own voices, Lecturer first needs to
know who they are.

```sh
lecturer draft-cast -o my_novel
```

This costs money. A model reads the whole book once. Lecturer first says
what it can cost at most, then asks `Proceed with this spend? [y/N]`. Type
`y` to go ahead; anything else spends nothing. To have it refuse outright
if the cost could pass a limit in dollars, add for example `--budget 5`.

It writes `cast.toml` and stops. **The file gives away the plot**: it holds
a synopsis, ending included.

## Correct the cast

Open `cast.toml` in a text editor. It looks like this:

```toml
reading = "cast" # Several people speak at length.
narrator = "ada"
synopsis = """
Ada waits a winter for the ferry.
"""

[ada]
name = "Ada"
aliases = ["Miss Marsh", "the girl"]
gender = "female"
age = "about thirty"
languages = {en = "native, Irish"}
person = "A surveyor who wants to get across before the thaw."
voice = "Low and dry, quicker when she is worried."

[ferryman]
name = "the ferryman"
gender = "male"
age = "old"
languages = {en = "fluent, French accent", fr = "native"}
person = "He runs the only boat, and would rather not."
voice = "Slow and rough."
```

Things worth checking:

- Everyone who speaks has a table, and nobody has two.
- `aliases` holds the other names the book uses for them.
- `narrator` is the id of the character who tells the story, that is, the
  word in square brackets. If the narrator isn't a character, there should
  be no such line.
- `gender`, `age`, `languages` and `voice` are right. Voices are found by
  them.
- `note`, if there is one, says that two characters may be the same person.

`reading` is only the model's advice. You choose the reading yourself
later.

An id is made of lower-case letters, digits and underscores, starting with
a letter. If you change one after glossing, add the old id to the aliases,
written with spaces instead of underscores: `old_man` becomes `"old man"`.

`draft-cast` never overwrites a cast. To have it drafted again, and pay
again, delete the file first.

## Collections of stories

When each section is a story of its own, ask for a cast for each:

```sh
lecturer draft-cast -o my_stories --stories
```

This costs money, one call per story. The files go in `cast/`, one per
story, each with a `section` line that names its story; leave that line
alone. To do only some, add `--sections` with words from the titles.
Stories that already have a cast are skipped.

`draft-voices` and `audition` don't work on collections, so voices for them
have to be entered by hand. See [casting.md](casting.md).

## Say what the pictures show

Skip this part if `extract` said nothing about pictures. Pictures are found
in EPUBs only. They are in the folder `figures/`, beside `figures.toml`,
which says where each one stands.

Do this before glossing. A picture that turns out to be a scene break
changes where scenes start, and a scene that has changed must be paid for
again.

An entry looks like this:

```toml
[1a2b3c4d]
image = "1a2b3c4d.png"
appears = 1
context = [
    "Chapter Two: The sign on the jetty read [figure 1a2b3c4d], and she stopped.",
]
script = ""
```

The eight letters and digits are the picture's name. Answer each picture in
one of these ways:

- **Write it.** Put what the listener should hear in `script`, such as
  `script = "no crossing today"`. It is spoken where the picture stands.
- **Record it.** Save a recording in `figures/` under the picture's name,
  such as `1a2b3c4d.wav`. It is used instead of the script. It may also be
  `.flac`, `.ogg`, `.opus` or `.mp3`.
- **Leave it out.** Add `leave_out = true` if the listener misses nothing.
- **Make it a scene break.** Add `scene_break = true` if it only divides
  the text. Lecturer marks some of these itself, by a guess. If one is a
  real picture, change it to `false` and write a script.
- **Do nothing**, if there is an `alt` line and it says enough. That is the
  ebook's own description, and it is read when there is nothing better.

A picture inside a sentence is part of that sentence, and whoever is
speaking reads it. A picture standing alone is described by a second voice.
With Kokoro that voice is fixed. With Fish it is the `[describer]` in
`voices.toml`, or the narrator if there is none.

Running `extract` again never overwrites an answer. It also tells you how
many pictures still have nothing to say in their place. You can change a
script or a recording at any time and just run `recite` again. Only turning
a scene break back into a picture needs the script made again.

### Have a model draft the descriptions

```sh
lecturer draft-figures -o my_novel
```

This costs money. It says what it can cost at most and asks, as
`draft-cast` does. It sends only the pictures that still have no answer,
with the text around them, and writes its answers in `figures.toml`.

Its entries are marked `drafted_by`. Where the model wasn't sure, a `doubt`
line says why. A wrong description sounds as sure as a right one, so have
someone who can see compare them with the pictures. Delete the `doubt` line
once it is settled.

### Use a recording for a special effect

A recording can hold anything, including what no reciter can do. Say a book
prints a line as a picture because a character speaks with two voices at
once. Record both, mix them in any sound editor, and save the result under
the picture's name. This works only where the book has a picture.

If several characters say the same picture, add the speaker's id:
`1a2b3c4d.ferryman.wav` is played where the ferryman is speaking, and
`1a2b3c4d.wav` everywhere else. The versions with an id are used only in
the `cast` reading, and not for the character who narrates. Write a
`script` as well, for the places no recording covers.

Recordings are played as they are, but at the loudness of the voices around
them and without the silence at either end.

## Gloss: find who says each line

Asking what it would cost is free, but needs your API key and the cast:

```sh
lecturer estimate-gloss -o my_novel
```

On a first book it may be able to price only half the work. In that case
gloss one chapter, and the rest can be priced from it:

```sh
lecturer redact -o my_novel --llm --sections '^Chapter One$'
```

This costs money. It prints the estimate and asks before spending. The
model labels each line with its speaker, and sometimes a note on delivery.
It never rewrites the words.

`--sections` takes a pattern that is looked for in the section titles, so
plain `Chapter 1` would also match Chapter 10. The `^` and `$` mark the
start and end of the title. Each
script file has its title on the first line; if you have none yet,
`lecturer redact -o my_novel` writes them to `redactions/book/` for free.

When the chapter looks right, do the rest:

```sh
lecturer redact -o my_novel --llm
```

Scenes already done are kept and not billed again, even if a run is cut
short. Editing the cast doesn't bill them again either.

## Read the review

Each run writes `redactions/glossed/review.md`, which lists what needs a
person. It quotes the book, so it can give things away. The main headings
are:

- **Not glossed yet.** The narrator reads these scenes.
- **No usable answer.** The next `redact --llm` asks, and pays, again.
- **Speakers not in the cast.** Add them to `cast.toml`, or add the name to
  someone's aliases, with spaces for underscores. Then run `redact --llm`
  again, which costs nothing if every scene is done.
- **Speaker unknown.** Correct these in the script, as described next.
- **Left out by the model.** The narrator reads these. Some are right, such
  as a quoted sign.
- **Pictures to settle.** Pictures with no answer, or with a doubt.

## Correct speakers by hand

First finish glossing and settle the cast, for this reason:

**Running `redact --llm` again rewrites every file in `redactions/glossed/`
and your corrections there are lost.** This happens even when it costs
nothing, and even with `--sections`. If you must run it, copy the folder
somewhere else first.

The script is one text file per section in `redactions/glossed/`. Each
passage has a tag line, then its words, then a blank line:

```text
[body speaker=ada]
"Is there a crossing today?"

[body pause=short]
she asked.

[body speaker=ferryman]
direction: he has already decided
"There might be."
```

- To change who speaks, change the id after `speaker=`.
- To give a line to the narrator, delete `speaker=` and the id.
- To find lines nobody could place, search for `speaker=unknown`. The
  narrator reads them until you change them.
- The `direction:` line is never spoken. Only Fish acts on it, and only
  when `recite` is given `--notes`.

Don't put a blank line inside a passage: what follows it would not be read.

## Choose a reading

- `book` is one narrator and the free script, with no model involved.
- `solo` is one narrator and the glossed script.
- `cast` gives each character a voice, from the same glossed script. A
  character who tells the story speaks their own lines in the narrator's
  voice.

They are kept side by side in `audio/`, so making one never replaces
another. Reciting any of them is free. `solo` and `cast` need the glossing
done first.

A `cast` reading needs `--engine fish`. Kokoro reads every character in the
same voice. Fish also needs a recording for the narrator, and one for each
character who should have their own voice. Setting that up is in
[casting.md](casting.md).

## Recite one chapter first

```sh
lecturer recite -o my_novel --variant cast --engine fish --sections '^Chapter One$'
```

Listen to the chapter in `audio/cast/`. If a line has the wrong speaker,
correct the script. If a voice is wrong, see [casting.md](casting.md). Then
run the same command again; a section that has changed is made again.

Fish checks its own work and lists what it is still unsure of in
`audio/cast/review.md`, along with any character who has no voice and was
read by the narrator.

For one narrator throughout, with Kokoro:

```sh
lecturer recite -o my_novel --variant solo --sections '^Chapter One$'
```

To leave out the descriptions of pictures, add `--no-descriptions`. Words
the book prints as pictures inside a sentence are still read.

## Recite the whole book

Use the same command without `--sections`:

```sh
lecturer recite -o my_novel --variant cast --engine fish
```

Chapters that haven't changed are kept, so you can stop and carry on. Give
the same options every time: another engine, voice or speed makes every
chapter again. Without `--variant` you get `book`, and without `--engine`,
Kokoro.

If it says a recording can't be played, or that there is nothing to hear in
it, replace that file and run it again. Recordings for pictures are all
checked before any reciting starts.

## Publish

```sh
lecturer publish -o my_novel --variant cast
```

This is free. It binds the chapters you have recited into one `.m4b`
audiobook with chapters, if ffmpeg is installed, plus an Opus file per
chapter and a playlist, all in `audio/cast/`. Recite first: if there is no
audio yet for that reading, `publish` recites the book itself, with Kokoro.

Titles, tags and the cover are in [getting-started.md](getting-started.md).
