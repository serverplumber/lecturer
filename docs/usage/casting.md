# Casting voices for a novel

This page is about giving the narrator and each character a voice of their
own, with a speech engine called Fish. Nothing on this page costs money,
but two earlier steps do: drafting the cast and working out who speaks. Do
those first, following [fiction.md](fiction.md).

A voice in Fish is a short recording of someone, which it imitates. It
takes the accent, the manner and the pace from the recording, so choosing a
voice means choosing a recording.

The usual order is:

1. Set up Fish, once.
2. `find-readers`, once, to list people who could be imitated.
3. `draft-voices`, to give everyone in the book a voice.
4. `audition`, to choose the main voices by ear.
5. `audition-review`, to find voices that are easy to confuse.
6. `recite`, to record the book.

The examples use a novel in the folder `my_novel`.

Collections of stories aren't supported by `draft-voices`, `audition` or
`audition-review`. They stop and say so. For a collection, write
`voices.toml` by hand, as described below; all its stories share that one
file.

## Set up Fish

Fish runs in a separate program, audio.cpp. You need an NVIDIA graphics
card. Lecturer's settings were found by trial on a card with 8 GB of
memory, of which Fish uses about 7.3 GB. Much of the model is held in
ordinary memory instead.

### Build audio.cpp

With Nix on Linux, run this in Lecturer's folder:

```sh
just audio-cpp
```

It finds out which card you have and builds audio.cpp for it. The first
time, it downloads about 1 GB of NVIDIA's libraries and compiles, which took
25 minutes on a recent laptop. Then say where the result is, under
`[lecturer]` in `lecturer.conf` ([getting-started.md](getting-started.md)
says where that file is):

```ini
audiocpp_server = ~/.local/share/lecturer/audio.cpp/bin/audiocpp_server
```

Run it again if you change your graphics card.

Without Nix, build [audio.cpp](https://github.com/0xShug0/audio.cpp)
yourself, following its own documentation, with support for CUDA and for
the model `fish_drama3`. Lecturer was tried with version 0.9.9. Give the
path to your own `audiocpp_server`, or leave the line out if that is a
command your shell can find.

Lecturer uses audio.cpp only for Fish. `flake.nix` lists a few other speech
models it is built to run, if you want to try them by themselves.

### Download the model

```sh
just fish
```

This is free, but it is a download of 17 GB. It names the main limits of
the [model's licence](https://huggingface.co/fishaudio/drama-3/blob/main/LICENSE)
and asks first. One of them is that you may not imitate an identifiable
person without their permission. If it is interrupted, run it again and it
carries on.

The model goes where Lecturer looks for it, in
`~/.cache/lecturer/drama-3/`. If you keep it somewhere else, name the file
in `lecturer.conf`, under `[lecturer]`:

```ini
fish_model = /path/to/drama-3-backbone-8bit-experts-Q2_K.gguf
```

### Use it

Lecturer starts the server when it needs it and stops it at the end. The
first passage waits for the model to load.

**Run one thing at a time on the graphics card.** Two Fish commands at once
won't fit on an 8 GB card, and Lecturer doesn't stop you from trying. Even
a video player can take enough memory to make it fail. This applies to
`audition`, `audition-review` and `recite --engine fish`.

If it goes wrong:

- `audiocpp_server not found` or `no Fish model at`: check the two paths in
  `lecturer.conf`.
- `audio.cpp didn't start` or `audio.cpp stopped answering`: the lines
  after it come from audio.cpp. Close whatever else is using the card and
  try again.

## List people who could be imitated

```sh
lecturer find-readers
```

This is free. It goes through two open collections made from LibriVox,
whose volunteers read books aloud: LibriTTS-R for English, and MLS for
French, Spanish, Italian and German. It lists people who read in English,
people who read in another language, and people who recorded in both.

The first run downloads about 120 MB. You can stop it and run it again:
readers already listed are kept, and it finishes with any it couldn't fetch
before.

To look at fewer languages, name them by code: `fr`, `es`, `it`, `de`.

```sh
lecturer find-readers --languages fr es
```

Add `--bilingual` to look only for people who recorded in English and
another language.

The list is `~/.local/share/lecturer/readers.json`, and every book uses it.
Its accents were guessed by software and are sometimes wrong. Only
listening can tell you.

## Give everyone a voice

```sh
lecturer draft-voices -o my_novel
```

This is free, and uses no language model. It gives the narrator and
everyone who speaks a different reader, downloads a recording of each into
`my_novel/voices/`, and lists them in `my_novel/voices.toml`. The biggest
parts choose first. If the book's pictures are described aloud, whoever
describes them gets a voice too, called `describer`.

It never changes a voice that is already there. If some recordings couldn't
be fetched, run it again for those.

If it says `nobody is left who could play` someone, run `find-readers`, or
write that voice by hand.

### What in cast.toml steers it

It goes by four keys of each character in `cast.toml`. Correct them before
you run it. A story told by one of its characters uses that character's
entry for the narrator.

```toml
[ferryman]
name = "the ferryman"
gender = "male"
age = "about 60"
voice = "Deep and gruff, slow to answer."
languages = { en = "native, Scottish", fr = "halting" }
```

`gender` is `male` or `female`. With anything else, either may be chosen.

`age` and `voice` are searched for these words, and nothing else in them
has any effect:

- For a lower voice: deep, low, gruff, grave, heavy, weighty, old, older,
  elderly, aged, stately, rough, middle-aged, grey-haired, or an age in
  figures from 50 to 99.
- For a higher voice: young, boy, boyish, girl, child, light, bright, high,
  shrill, giggle, lively, eager, teen, or an age in figures from 10 to 19.
- For a calmer voice: dry, level, flat, quiet, deadpan, laconic, even,
  bland, curt, terse, slow.

With no word for pitch, or words for both, it looks for a voice in the
middle. Without a word for calm, it prefers a lively one. The words count
even in a sentence that denies them: "not old" asks for a lower voice.

`languages` holds the accent, and it must be in the text for `en`. An
accent mentioned only in `voice` is not seen. It recognises:

- American, Canadian, Australian, New Zealand, South African, Indian,
  Jamaican
- British, Brit, English, London, Cockney: all cast as English
- Scottish, Scotch, Scots, Irish, Welsh
- French, Francophone, Quebecer, Québécois: all cast as French
- Spanish, Hispanophone, German, Italian, Dutch, Czech, Chinese
- Greek, Russian, Polish: all cast as Eastern European

If it names two, the first counts. Any other accent, such as Texan or
Norwegian, is not recognised, and you aren't told. That character gets the
commonest accent among the rest of the cast, or an American if nobody has
one. The same happens when nobody with the right accent is left. Look for a
voice yourself in that case, or use your own recording.

Other languages matter too:

- Someone whose French, Spanish, Italian or German is described as
  `native`, and whose English isn't, gets a reader recorded in that
  language. Their English will have that accent.
- For anyone else, readers who have the character's other languages are
  preferred, unless the text says little, some, halting, broken or limited.

To cast someone again after correcting `cast.toml`, delete their table from
`voices.toml` and run `draft-voices` again. If nothing else has changed you
will probably get the same reader; use `audition` to hear others.

## What is in voices.toml

There is one table for each voice. `[narrator]` must be there, and reads
whatever nobody else does. The others are named as in `cast.toml`.

```toml
[narrator]
clip = "voices/narrator.wav"
text = "The exact words spoken in the recording."

[ada]
clip = "voices/ada.wav"
text = "Her exact words, and then the French ones."
speaks = ["fr"]
reader = "1234"
chosen = true
```

- `clip`, required: the recording to imitate. A path that isn't absolute
  starts from the book's folder.
- `text`, required: what is said in the recording, word for word.
- `speaks`, optional: languages besides English this voice sounds native
  in, as a list of codes. See "Foreign words" below.
- `reader`: the person's number in the list of readers. Leave it out for a
  recording of your own.
- `chosen`: `true` once you have cast the voice in `audition`, so that it
  doesn't ask again.

`voices.toml` may be changed by hand at any time. A speaker with no table
is read by the narrator, and `my_novel/audio/cast/review.md` says how many
lines that was.

## Choose the main voices by ear

```sh
lecturer audition -o my_novel
```

This is free. For each of the eight biggest parts, the narrator first, it
finds five readers and records each saying the same two lines of that
character's own. The lines come from the first part of the book, so later
ones aren't given away. You start listening as soon as the first is
recorded, and the rest are recorded meanwhile.

It needs one of these to play sound: `mpv`, `ffplay`, `pw-play`, `aplay` or
`afplay`.

Each choice is a single key, without Enter. A key also stops the playing.

- `c`: cast this voice in this part
- `j`: next voice
- `k`: previous voice
- `a`: again
- `d`: delete this voice from this character's list. Other characters may
  still be offered it.
- `s`: same voice, different sample
- `r`: save this voice to your company with a note, without casting it
- `x`: never offer this voice again, in any book
- `m`: five more voices
- `l`: leave this character for later
- `q`: stop here
- `h` or `?`: say all the keys; the recording goes on playing

Try `s` before giving up on a voice. The same person can sound quite
different in another recording.

After `c` or `r` it asks "What do you hear, in a few words?" Type a note
and press Enter, or only Enter to say nothing. If the lines had foreign
words that Lecturer knows about, it then asks whether each language sounded
native: `y`, `n`, or Enter if you can't say.

**Your note can change the accent.** An accent named in it, from the list
above, replaces the software's guess. "Brit with good French" makes the
reader English.

If you cast someone who already had a small part, that part gets the voice
you have just replaced.

### Prepare the recordings beforehand

Without a terminal to answer from, `audition` only makes the recordings:

```sh
lecturer audition -o my_novel < /dev/null
```

Run it as usual afterwards, and there is no waiting for those voices.

### Stop, and go back later

Press `q`, and run the same command to carry on. Everything is kept in
`my_novel/auditions/`. Parts you have cast aren't asked about again, nor
are voices you put in `voices.toml` by hand.

To hear others for one part, whether or not it is settled, name it as in
`cast.toml`, or use `narrator`:

```sh
lecturer audition -o my_novel --character ferryman
```

To go through more or fewer of the biggest parts:

```sh
lecturer audition -o my_novel --parts 12
```

If you change a character's sex, age, voice or languages in `cast.toml`, a
new list of readers is made for them.

## Compare the voices with each other

```sh
lecturer audition-review -o my_novel
```

This is free, and needs `voices.toml`. It plays the 20 biggest parts as
they are cast, women then men, each from the lowest voice to the highest,
so that the easiest to confuse come together. `--parts` changes how many.
It first records anyone you haven't auditioned, which takes about half a
minute each. You can prepare these with `< /dev/null` too.

It begins with the pairs that share scenes and measure alike. Then for each
voice it says the name, the pitch, the number of lines, and the voice
closest to it.

- `j`: next voice
- `k`: previous voice
- `a`: again
- `b`: back to back with the voice most like it
- `c`: change this voice: audition others for the part, with the same keys
  as `audition`; `l` or `q` there comes back without changing anything
- `q`: finish
- `h` or `?`: say all the keys

"Very alike" means that two voices measure as close as one person usually
does to themselves. "Rather alike" is a weaker resemblance, which about one
pair in ten has by chance. "Often together" means that they speak within a
few lines of each other at least ten times.

The measurement is of the sound of the voice, not of accent or manner, and
it only compares voices of the same sex. Two voices it calls alike may be
easy to tell apart, and two it doesn't may not be. It tells you where to
listen, and you decide.

## Your company of readers

Every voice you cast, note or refuse in `audition` is remembered for later
books. These readers are your company: a file `company.toml` and a
recording of each, in `~/.local/share/lecturer/company/`. To keep it
elsewhere, set `company_dir` under `[lecturer]` in `lecturer.conf`.

`draft-voices` and `audition` prefer people in the company to strangers who
fit about as well. What you noted overrules the list of readers.

You may edit `company.toml`. In each reader's table, `heard` is your note,
`accent` is their accent in English, and `speaks` lists the other languages
they sound native in. `avoid = true` means they are never offered again:
delete that line to undo `x`.

## Use a recording of your own

Any voice can be imitated from a recording you make. Get the person's
permission first, and tell them what it is for.

- Record 7 to 14 seconds of them reading a sentence or two aloud, which is
  the length Lecturer looks for in its English readers.
- Have them read as you want the book read. A list of words will give you
  someone reading lists.
- Use a quiet room, and cut off any silence at the ends. Room noise and
  long pauses are imitated along with the voice.
- The accent comes from the recording. For someone who speaks two
  languages, have them say something in each, with a short gap between.

Save it as a WAV file. If you have `ffmpeg`, this converts a recording,
starting 2 seconds in and keeping 12 seconds:

```sh
ffmpeg -ss 2 -i recording.m4a -t 12 -ac 1 my_novel/voices/ada_mine.wav
```

Then change that person's table in `voices.toml`, or add one:

```toml
[ada]
clip = "voices/ada_mine.wav"
text = "Exactly what she says in the recording, and nothing she doesn't."
```

Write down every word that is said, and no others, with its punctuation.
Take out the old `reader`, `chosen` and `speaks` lines, which were about
somebody else.

To hear it on the character's own lines before recording the book, run
`audition-review`.

## Foreign words and names

A voice whose recording holds good French usually reads French words well
in an English sentence, with no help. Try another recording before you try
spellings.

For other voices, and for names, add an entry to `my_novel/lexicon.json`
([monographs.md](monographs.md) describes the file):

```json
{
 "Ferrand": {"ipa": "fɛrˈɑn", "from": "fr"},
 "Ysolde": {"as": "Izolda"}
}
```

- `ipa` gives the sounds. Fish can only be given sounds that English has.
  If the word has any other, `as` is used if there is one.
- `as` gives another spelling, which is read instead.
- `from` says which language the word belongs to. A voice whose `speaks`
  lists that language gets the word as the book prints it, and so does a
  line wholly in that language. Leave `from` out if the word goes wrong for
  everyone. An entry with only `from` does nothing.

An entry that has only `lang` works for Kokoro, the other engine, but not
for Fish. When `recite` meets entries it can't use, it says
`lexicon entries Fish can't use, read as written` and lists them.

`audition` picks a line with one of these words in it when it can. That is
also how it knows to ask whether a language sounded native, so add the
entries before you audition.

## Record the book

```sh
lecturer recite -o my_novel --engine fish --variant cast
```

This is free. On an 8 GB card it takes one and a half to two times as long
as the finished recording lasts, so leave a novel running overnight, or
longer. [fiction.md](fiction.md) covers the other readings, and publishing.

Each passage is checked, and recorded again up to three times if it seems
wrong. Whatever is still doubtful is listed in
`my_novel/audio/cast/review.md`. That file quotes the story, so the
terminal only says how many there are.

If you change a voice or a lexicon entry, run `recite` again. Changing any
voice puts every section together afresh, but passages that haven't changed
aren't recorded again.
