"""Kokoro TTS through ONNX runtime — 82M parameters, faster than realtime on CPU.

The model and voice files are fetched once into the user cache. Kokoro
speaks from a fixed catalogue of voices (no cloning); the voice's prefix
decides the English flavour (``af_``/``am_`` American, ``bf_``/``bm_``
British). Not every voice can read this prose: af_heart and af_bella
insert loud glottal pauses before vowel-initial words ("freelance —
experts"); af_aoede, af_jessica, af_kore, and af_river measured clean.

Tagged utterances in languages Kokoro was trained on switch to a native
voice; Latin and Ancient Greek are spoken in the lecture's own voice with
espeak's classical phonemes. Languages with no espeak path (``he``, ``ar``)
are declined and counted in ``skipped``.
"""

import os
import re
import urllib.request
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
from kokoro_onnx import SAMPLE_RATE, Kokoro

from recitation.lexicon import Lexicon
from redaction import Manner, Utterance, point

_RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
_MODEL = "kokoro-v1.0.onnx"
_VOICES = "voices-v1.0.bin"

# Languages the reciter can speak, with the espeak code and the voice that
# carries each. A named voice switches speaker mid-lecture (Kokoro trained
# on these); ``None`` keeps the lecture's own voice and only switches the
# phonemes, always towards how scholars actually read aloud: Latin through
# Italian rules (ecclesiastical), Greek through Modern Greek values
# (Reuchlinian — espeak's el reads polytonic natively and its phonemes sit
# closer to Kokoro's training than reconstructed grc). Correct phonemes in
# the lecturer's voice beat anglicisation or silence. Anything else (he,
# ar, ...) is skipped and counted.
_TONGUES: dict[str, tuple[str, str | None]] = {
    "it": ("it", "if_sara"),
    "fr": ("fr-fr", "ff_siwis"),
    "es": ("es", "ef_dora"),
    "pt": ("pt-br", "pf_dora"),
    "hi": ("hi", "hf_alpha"),
    "la": ("it", None),
    "grc": ("el", None),
    "el": ("el", None),
}

# Pictures are described in another voice, so that it is plain which words
# aren't the author's.
_DESCRIBER = "am_fenrir"  # the nearest in level of the men tried, with no stray pauses

# Kokoro synthesises at most 510 phonemes at a go; fed more, kokoro-onnx
# splices batches at arbitrary word gaps, which lands mid-sentence in long
# academic paragraphs and sounds like randomly sprinkled commas. We chunk at
# sentence boundaries well under the limit instead (phonemes run ≈1.04 per
# character on this corpus) and rejoin with a natural sentence gap.
_CHUNK_CHARS = 380
_CHUNK_GAP = 0.2  # seconds
_GREEK_SCRIPT = re.compile(r"[\u0370-\u03ff\u1f00-\u1fff]")
_SENTENCE = re.compile(r"[^.!?…]*(?:[.!?…]+[)\]\"'”’]*\s*|$)")  # noqa: RUF001
_CLAUSE = re.compile(r"[^,;:]*(?:[,;:]\s*|$)")


class KokoroReciter:
    sample_rate = SAMPLE_RATE

    def __init__(
        self,
        voice: str = "af_kore+af_aoede",
        speed: float = 1.0,
        cache_dir: Path | None = None,
        lexicon: Lexicon | None = None,
        log: Callable[[str], None] = lambda message: None,
    ) -> None:
        self._lexicon = lexicon
        cache = cache_dir or _default_cache()
        model = _fetch(f"{_RELEASE}/{_MODEL}", cache / _MODEL, log)
        voices = _fetch(f"{_RELEASE}/{_VOICES}", cache / _VOICES, log)
        self._kokoro = Kokoro(str(model), str(voices))
        self.fingerprint = f"kokoro:{voice}:{speed}"
        self._voice = self._style(voice)
        self._speed = speed
        self._lang = "en-gb" if voice.startswith("b") else "en-us"
        self.skipped: Counter[str] = Counter()

    def _style(self, voice: str) -> str | np.ndarray:
        """Resolve a voice name, or blend ``af_kore+af_aoede`` into one style.

        Voices are style vectors, so a mix is their weighted mean; weight
        with ``af_kore:2+af_aoede:1``, unweighted parts count once.
        """
        if "+" not in voice:
            return voice
        styles, factors = [], []
        for part in voice.split("+"):
            name, _, weight = part.partition(":")
            styles.append(self._kokoro.get_voice_style(name.strip()))
            factors.append(float(weight) if weight else 1.0)
        return np.average(styles, axis=0, weights=factors).astype(np.float32)

    def utter(self, utterance: Utterance) -> np.ndarray | None:
        text = utterance.text
        if utterance.lang == "en":
            # Kinds that point their own scripts pass through here unchanged.
            text = point(text)
            lang, voice = self._lang, self._voice
            if utterance.manner is Manner.DESCRIPTION:
                lang, voice = "en-us", _DESCRIBER
        elif utterance.lang in _TONGUES:
            # transliteration-aware routing lives in _route (el falls back to
            # English on Latin script, so those read by Italian rules)
            lang = self._route(utterance.lang, text)
            voice = _TONGUES[utterance.lang][1] or self._voice
        else:
            self.skipped[utterance.lang] += 1
            return None
        gap = np.zeros(int(_CHUNK_GAP * self.sample_rate), dtype=np.float32)
        pieces: list[np.ndarray] = []
        for chunk in _chunks(text):
            samples = self._synthesise(chunk, lang, voice)
            if pieces:
                pieces.append(gap)
            pieces.append(samples)
        return np.concatenate(pieces) if pieces else None

    def _synthesise(self, chunk: str, lang: str, voice) -> np.ndarray:
        """One synthesis call, consulting the lexicon where it applies."""
        pointed = self._lexicon.split(chunk) if self._lexicon is not None else None
        if pointed is None:
            samples, _rate = self._kokoro.create(chunk, voice=voice, speed=self._speed, lang=lang)
            return samples
        phonemes = " ".join(self._phonemes(text, entry, lang) for text, entry in pointed)
        samples, _rate = self._kokoro.create(
            phonemes, voice=voice, speed=self._speed, is_phonemes=True
        )
        return samples

    def _phonemes(self, text: str, entry: dict | None, lang: str) -> str:
        """Phonemize one lexicon piece by its mechanism."""
        if entry is None:
            return self._kokoro.tokenizer.phonemize(text, lang)
        if "ipa" in entry:
            return entry["ipa"]
        if "as" in entry:
            respelt = entry["as"]
            route = "el" if _GREEK_SCRIPT.search(respelt) else lang
            return self._kokoro.tokenizer.phonemize(respelt, route)
        return self._kokoro.tokenizer.phonemize(text, self._route(entry["lang"], text))

    def _route(self, lang: str, text: str) -> str:
        """The espeak code a language tag resolves to, transliteration-aware."""
        if lang == "en":
            return self._lang
        if lang in _TONGUES:
            if lang == "grc" and not _GREEK_SCRIPT.search(text):
                return "it"
            return _TONGUES[lang][0]
        return lang

    def lexicon_digest(self, text: str) -> str:
        """Hook for the audio signature — see ``recite``."""
        return self._lexicon.digest_for(text) if self._lexicon is not None else ""


def _chunks(text: str, budget: int = _CHUNK_CHARS) -> Iterator[str]:
    """Split ``text`` into synthesis chunks that end at sentence boundaries.

    Sentences pack greedily up to the budget; a single sentence that
    overflows it on its own (this corpus has 500-character sentences) is
    packed the same way at clause punctuation, so any remaining splice
    falls where a pause belongs anyway.
    """
    current = ""
    for sentence in _SENTENCE.findall(text):
        if not sentence.strip():
            continue
        for part in _pack(sentence, budget):
            if current and len(current) + len(part) > budget:
                yield current.strip()
                current = part
            else:
                current += part
    if current.strip():
        yield current.strip()


def _pack(sentence: str, budget: int) -> Iterator[str]:
    if len(sentence) <= budget:
        yield sentence
        return
    current = ""
    for clause in _CLAUSE.findall(sentence):
        if current and len(current) + len(clause) > budget:
            yield current
            current = clause
        else:
            current += clause
    if current:
        yield current


def _default_cache() -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return base / "lecturer"


def _fetch(url: str, path: Path, log: Callable[[str], None]) -> Path:
    """Download ``url`` to ``path`` once, atomically."""
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    log(f"fetching {path.name} ...")
    partial = path.with_suffix(path.suffix + ".part")
    urllib.request.urlretrieve(url, partial)
    partial.rename(path)
    return path
