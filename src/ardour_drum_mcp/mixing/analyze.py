"""Measure rendered audio: loudness, peaks, tone, stereo, and how groups compete with each other."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from itertools import combinations
from pathlib import Path

import numpy as np
import pyloudnorm
import soundfile as sf
from scipy.signal import resample_poly, welch

BANDS = {
    "sub": (20, 60),
    "bass": (60, 120),
    "low mids": (120, 400),
    "mids": (400, 2000),
    "presence": (2000, 6000),
    "air": (6000, 16000),
}
SILENCE_LUFS = -70.0
FFT = 8192
# Third-octave-ish bands for comparing groups.
FINE_EDGES = np.geomspace(40, 16000, 27)
TINY = 1e-12


@dataclass
class Measures:
    lufs: float
    loudest: float  # loudest 3 seconds, LUFS
    swing: float  # quiet parts to loud parts, LU
    true_peak: float  # dBTP
    clipped: int  # samples over full scale
    punch: float  # true peak minus loudness, dB
    bands: dict[str, float]  # dB relative to the whole signal
    side: float  # stereo difference relative to the middle, dB
    low_match: float  # left/right correlation below 120 Hz
    mono_loss: float  # level change when summed to mono, dB
    lean: float  # left minus right, dB

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class Clash:
    a: str  # the louder of the two in this band
    b: str
    band: str
    share: float  # of the time both play
    gap: float  # dB between them


def db(power: float) -> float:
    return float(10 * np.log10(max(power, TINY)))


def load(path: Path) -> tuple[np.ndarray, int]:
    data, rate = sf.read(path, always_2d=True)
    return (np.repeat(data, 2, axis=1) if data.shape[1] == 1 else data[:, :2]), rate


def loudness(data: np.ndarray, rate: int) -> float:
    if len(data) < 0.5 * rate or not data.any():
        return SILENCE_LUFS
    return max(SILENCE_LUFS, float(pyloudnorm.Meter(rate).integrated_loudness(data)))


def true_peak(data: np.ndarray, rate: int) -> float:
    """Highest level between samples too (4x oversampled), in dBTP."""
    step, pad, top = 1 << 18, 64, 0.0
    for i in range(0, len(data), step):
        lead = min(i, pad)
        up = resample_poly(data[i - lead: i + step + pad], 4, 1, axis=0)
        # Cutting audio into blocks rings at the cuts, so the overlap isn't counted.
        top = max(top, float(np.abs(up[lead * 4: (lead + step) * 4]).max()))
    return 2 * db(top)


def _band_power(freqs: np.ndarray, psd: np.ndarray, lo: float, hi: float) -> float:
    return float(psd[(freqs >= lo) & (freqs < hi)].sum())


def measure(data: np.ndarray, rate: int) -> Measures | None:
    """None if the audio is silent."""
    level = loudness(data, rate)
    if level <= SILENCE_LUFS:
        return None
    windows = [loudness(data[i: i + 3 * rate], rate) for i in range(0, max(1, len(data) - 3 * rate + 1), rate)]
    audible = [w for w in windows if w > level - 20] or [level]
    peak = true_peak(data, rate)

    left, right = data.T
    freqs, power = welch(np.stack([left, right, (left + right) / 2, (left - right) / 2]), rate, nperseg=min(FFT, len(data)))
    both = (power[0] + power[1]) / 2
    total = _band_power(freqs, both, 20, 16000)
    low = freqs < 120
    # Correlation from mid and side power: +1 identical, 0 unrelated, -1 opposite.
    mid_low, side_low = power[2][low].sum(), power[3][low].sum()
    return Measures(
        lufs=level,
        loudest=max(windows),
        swing=float(np.percentile(audible, 95) - np.percentile(audible, 10)),
        true_peak=peak,
        clipped=int((np.abs(data) > 1.0).sum()),
        punch=peak - level,
        bands={n: db(_band_power(freqs, both, *edges) / max(total, TINY)) for n, edges in BANDS.items()},
        side=db(power[3].sum() / max(power[2].sum(), TINY)),
        low_match=float((mid_low - side_low) / max(mid_low + side_low, TINY)),
        mono_loss=db(power[2].sum() / max(both.sum(), TINY)),
        lean=db(power[0].sum()) - db(power[1].sum()),
    )


def _fine_levels(data: np.ndarray, rate: int) -> np.ndarray:
    """Power per fine band (rows) and moment (columns)."""
    hop = FFT // 2
    count = 1 + max(0, len(data) - FFT) // hop
    window = np.hanning(FFT)[:, None]
    index = np.digitize(np.fft.rfftfreq(FFT, 1 / rate), FINE_EDGES) - 1
    out = np.zeros((len(FINE_EDGES) - 1, count))
    for t in range(count):
        block = data[t * hop: t * hop + FFT]
        if len(block) < FFT:
            break
        spectrum = (np.abs(np.fft.rfft(block * window, axis=0)) ** 2).sum(axis=1)
        for b in range(len(out)):
            out[b, t] = spectrum[index == b].sum()
    return out


def compare_groups(parts: dict[str, tuple[np.ndarray, int]]) -> tuple[dict[str, float], list[Clash]]:
    """How far each group stands out from the rest (dB, in its three clearest bands), and which
    pairs sit at the same level in a band that matters to both."""
    levels = {name: _fine_levels(*part) for name, part in parts.items()}
    active = {}
    for name, lv in levels.items():
        total = lv.sum(axis=0)
        active[name] = total > np.percentile(total, 95) * 1e-3
    stands_out = {}
    for name, lv in levels.items():
        others = sum((o for n, o in levels.items() if n != name), np.zeros_like(lv))
        frames = active[name] & (others.sum(axis=0) > TINY)
        if len(levels) > 1 and frames.any():
            ratio = 10 * np.log10((lv[:, frames] + TINY) / (others[:, frames] + TINY))
            stands_out[name] = float(np.median(np.sort(ratio, axis=0)[-3:].mean(axis=0)))

    centres = np.sqrt(FINE_EDGES[:-1] * FINE_EDGES[1:])
    clashes = []
    for a, b in combinations(levels, 2):
        together = active[a] & active[b]
        if together.mean() < 0.05:
            continue
        for band, (lo, hi) in BANDS.items():
            rows = (centres >= lo) & (centres < hi)
            if not rows.any():
                continue
            pa, pb = (10 * np.log10(levels[n][rows][:, together].sum(axis=0) + TINY) for n in (a, b))
            ta, tb = (10 * np.log10(levels[n][:, together].sum(axis=0) + TINY) for n in (a, b))
            fight = (np.abs(pa - pb) < 4) & (pa > ta - 8) & (pb > tb - 8)
            if fight.mean() >= 0.35:
                gap = float(np.median(pa - pb))
                loud, soft = (a, b) if gap >= 0 else (b, a)
                clashes.append(Clash(loud, soft, band, float(fight.mean()), abs(gap)))
    return stands_out, sorted(clashes, key=lambda c: -c.share)
