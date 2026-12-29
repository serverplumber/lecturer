"""Recordings somebody has made, to be played in place of a voice."""

from collections.abc import Sequence
from pathlib import Path

import numpy as np
import soundfile
import soxr

_FLOOR = 0.01  # quieter than this is the room, not the recording
_MARGIN = 0.03  # seconds kept either side of the sound


class RecordingError(ValueError):
    """A recording that can't be played."""


def check_recording(path: Path) -> None:
    """Raise :class:`RecordingError` unless ``path`` opens and has sound in it."""
    play(path, 16000)


def play(path: Path, sample_rate: int) -> np.ndarray:
    """A recording as one channel at ``sample_rate``, without the silence at its ends."""
    try:
        samples, rate = soundfile.read(path, dtype="float32", always_2d=True)
    except (OSError, soundfile.LibsndfileError) as error:
        raise RecordingError(f"can't play {path}: {error}") from error
    mono = samples.mean(axis=1)
    loud = np.flatnonzero(np.abs(mono) > _FLOOR)
    if not len(loud):
        raise RecordingError(f"there is nothing to hear in {path}")
    margin = int(_MARGIN * rate)
    mono = mono[max(0, loud[0] - margin) : loud[-1] + margin]
    return soxr.resample(mono, rate, sample_rate)


def voice_level(pieces: Sequence[np.ndarray]) -> float:
    """How loud these are together, leaving their silences out; 0 for silence."""
    loud = [piece[np.abs(piece) > _FLOOR] for piece in pieces]
    count = sum(map(len, loud))
    return float(np.sqrt(sum(float(np.sum(piece**2)) for piece in loud) / count)) if count else 0.0
