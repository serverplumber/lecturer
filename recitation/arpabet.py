"""IPA to Arpabet, the spelling of English sounds that Fish reads best.

``lexicon.json`` keeps one pronunciation per word, in IPA, for every engine.
Only English sounds have an Arpabet letter; anything else gives ``None`` and
the engine falls back on the word as written.
"""

import re

# ruff: noqa: RUF001

_VOWELS = {
    "aɪ": "AY", "aʊ": "AW", "eɪ": "EY", "oʊ": "OW", "əʊ": "OW", "ɔɪ": "OY", "ɔj": "OY",
    "ɝ": "ER", "ɜɹ": "ER", "ɚ": "ER", "əɹ": "ER", "ɜ": "ER",
    "i": "IY", "ɪ": "IH", "ɛ": "EH", "e": "EY", "æ": "AE", "ɑ": "AA", "a": "AA", "ɒ": "AA",
    "ɔ": "AO", "o": "OW", "ʊ": "UH", "u": "UW", "ʌ": "AH", "ə": "AH", "ɐ": "AH", "ᵻ": "IH",
    # Kokoro's own letters for the diphthongs.
    "A": "EY", "I": "AY", "O": "OW", "W": "AW", "Y": "OY",
}  # fmt: skip
_CONSONANTS = {
    "tʃ": "CH", "ʧ": "CH", "dʒ": "JH", "ʤ": "JH", "ʃ": "SH", "ʒ": "ZH", "θ": "TH", "ð": "DH",
    "ŋ": "NG", "ɹ": "R", "r": "R", "ɾ": "T", "j": "Y", "h": "HH", "ɡ": "G", "g": "G",
    **{letter: letter.upper() for letter in "bdfklmnpstvwz"},
}  # fmt: skip
_SOUNDS = _VOWELS | _CONSONANTS
_TOKEN = re.compile("|".join(sorted(map(re.escape, _SOUNDS), key=len, reverse=True)) + r"|[ˈˌ]|\s+")
_SILENT = re.compile(r"[ː.\u0361\u200d]")
_STRESS = {"ˈ": "1", "ˌ": "2"}


def arpabet(ipa: str) -> str | None:
    """``ipa`` in Arpabet, or ``None`` if it has a sound English lacks.

    A stress mark counts for the next vowel, so it may stand before the
    syllable, as dictionaries print it, or before the vowel, as Kokoro wants.
    """
    bare = _SILENT.sub("", ipa)
    sounds: list[str] = []
    stress, at = "0", 0
    while at < len(bare):
        match = _TOKEN.match(bare, at)
        if match is None:
            return None
        token, at = match.group(), match.end()
        if token.isspace():  # kept until here so that sounds don't join across words
            continue
        if token in _STRESS:
            stress = _STRESS[token]
        elif token in _VOWELS:
            sounds.append(_VOWELS[token] + stress)
            stress = "0"
        else:
            sounds.append(_CONSONANTS[token])
    spoken = [sound for sound in sounds if sound[-1].isdigit()]
    if len(spoken) == 1:  # a word of one syllable is stressed, marked or not
        sounds = [f"{sound[:-1]}1" if sound is spoken[0] else sound for sound in sounds]
    return " ".join(sounds) or None
