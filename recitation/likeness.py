"""How alike two voices sound, so that a listener knows which pairs to compare.

Pitch alone can't say: two people at one pitch are usually easy to tell apart.
What is measured is timbre, the average shape of the spectrum. On 105 audition
recordings of 78 readers, it put a reader closer to themselves saying something
else than to another reader at the same pitch 98 times in 100; pitch did no
better than chance. It hears resemblance, not accent or manner, and it only
ever says where to listen.
"""

from dataclasses import dataclass

import numpy as np
import soxr

_RATE = 16000
_WINDOW, _STEP = 400, 160
_BANDS, _KEPT = 40, 19
_PITCHED = 1024
_LOWEST, _HIGHEST = 70, 355  # Hz
# How much each figure varies from reader to reader, from the same recordings.
_SPREAD = np.array(
    [
        11.980,
        7.874,
        6.996,
        6.343,
        5.188,
        5.227,
        4.839,
        3.556,
        4.002,
        3.233,
        3.687,
        3.210,
        3.180,
        3.431,
        2.555,
        2.331,
        2.604,
        1.607,
        2.006,
    ]
)
ALIKE = 3.3  # 9 in 10 pairs from one reader are closer than this, and 1 in 100 from two
RATHER = 4.4  # 1 in 10 from two readers


@dataclass(frozen=True)
class Profile:
    pitch: float  # Hz, the middle of what was said
    timbre: np.ndarray


def profile(samples: np.ndarray, rate: int) -> Profile:
    sound = soxr.resample(samples.astype(np.float32), rate, _RATE)
    return Profile(_pitch(sound), _timbre(sound))


def apart(one: Profile, other: Profile) -> float:
    """Under ``ALIKE``, they are as close as one reader is to themselves."""
    return float(np.linalg.norm((one.timbre - other.timbre) / _SPREAD))


def _timbre(sound: np.ndarray) -> np.ndarray:
    """Mean cepstrum of the louder frames, without the figure for loudness."""
    sharpened = np.append(sound[0], sound[1:] - 0.97 * sound[:-1])
    frames = np.lib.stride_tricks.sliding_window_view(sharpened, _WINDOW)[::_STEP]
    level = np.sqrt((frames**2).mean(axis=1))
    frames = frames[level > 0.15 * np.percentile(level, 95)] * np.hanning(_WINDOW)
    power = np.abs(np.fft.rfft(frames, 512)) ** 2
    bottom, top = (2595 * float(np.log10(1 + hertz / 700)) for hertz in (60, 7600))
    mel = np.linspace(bottom, top, _BANDS + 2)
    edges = 700 * (10 ** (mel / 2595) - 1) / _RATE * 512
    low, middle, high = edges[:-2, None], edges[1:-1, None], edges[2:, None]
    bins = np.arange(power.shape[1])
    bands = np.minimum((bins - low) / (middle - low), (high - bins) / (high - middle))
    heard = np.log(power @ np.maximum(0, bands).T + 1e-8)
    order = np.arange(1, _KEPT + 1)[:, None]
    waves = np.cos(np.pi / _BANDS * (np.arange(_BANDS) + 0.5) * order)
    return (heard @ waves.T).mean(axis=0)


def _pitch(sound: np.ndarray) -> float:
    frames = np.lib.stride_tricks.sliding_window_view(sound, _PITCHED)[::320]
    level = np.sqrt((frames**2).mean(axis=1))
    frames = frames[level > 0.3 * np.percentile(level, 95)]
    frames = frames - frames.mean(axis=1, keepdims=True)
    echo = np.fft.irfft(np.abs(np.fft.rfft(frames, 2 * _PITCHED)) ** 2)[:, :_PITCHED]
    shortest = _RATE // _HIGHEST
    lags = echo[:, shortest : _RATE // _LOWEST]
    voiced = lags.max(axis=1) > 0.5 * echo[:, 0]
    if not voiced.any():
        return 0.0
    return float(np.median(_RATE / (lags[voiced].argmax(axis=1) + shortest)))
