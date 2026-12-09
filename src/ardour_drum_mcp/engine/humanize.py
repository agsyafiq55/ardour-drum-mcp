"""Make rendered drum hits sound played: dynamics and timing per limb.

What it does, in order (numbers and sources:
.claude/skills/drum-arrangement/references/velocity-humanize.md):

- Accents: hits on the beat are louder than off-beat ones (more so on cymbals);
  the first beat of each bar, and more of each 4-bar phrase, gets a lift.
- Fills grow louder towards their end (crescendo into the crash).
- Fast runs are softer: a drummer can't hit full force at blast speed.
- Alternation: in fast runs every second stroke is the weaker hand; on the kick
  every second stroke is the second foot (off with flat_kick).
- Ride bell and china stay at 110 or more: sampled kits play weak samples below.
- Drift: each limb's velocity and timing wander slowly (an AR(1) random walk)
  plus a little jitter. Listeners hear correlated drift as human and independent
  per-note noise as random.

Timing offsets are capped at a fraction of the grid step so fast patterns keep
their order, and never move a note out of its section.
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from typing import Protocol

DEFAULT_AMOUNT = 6

# Lane -> limb. Each limb gets its own drift.
LIMB = {
    "K": "kick",
    "P": "hat_foot",
    "S": "snare",
    "T1": "toms",
    "T2": "toms",
    "F1": "toms",
    "F2": "toms",
    "H": "cymbals",
    "O": "cymbals",
    "R": "cymbals",
    "B": "cymbals",
    "C": "cymbals",
    "C2": "cymbals",
    "X": "cymbals",
}
HAND_LANES = frozenset(lane for lane, limb in LIMB.items() if limb not in ("kick", "hat_foot"))

# Timing spread (ms) per limb at DEFAULT_AMOUNT; from our first editing session.
TIMING_SD_MS = {"kick": 2.0, "hat_foot": 2.0, "snare": 3.0, "toms": 3.5, "cymbals": 4.0}
TIMING_CAP_STEP_FRACTION = 0.10
TIMING_CAP_MS = 15.0
TIMING_RHO = 0.9          # drift correlation from one hit of a limb to the next

VELOCITY_RHO = 0.85
VELOCITY_DRIFT_SD = 0.5   # x amount: spread of the slow drift
VELOCITY_JITTER = 0.3     # x amount: +/- of the per-hit jitter

# Accent by position in the beat: on the beat, 8th off-beat, 16th, anything finer.
CYMBAL_ACCENT = (4, -4, -7, -9)
DRUM_ACCENT = (2, 0, -2, -3)
BAR_ACCENT = 3
PHRASE_ACCENT = 3         # on top of BAR_ACCENT, every PHRASE_BARS bars
PHRASE_BARS = 4
FILL_RAMP = (-10, 8)      # fill velocity change at its start and end
WEAK_STROKE = 4           # weaker hand / second foot in alternating runs
# Strokes on one lane closer than this alternate hands. Groove lines like a blast
# snare stay one hand until it can't keep up; fills are played hand to hand.
ALTERNATE_BELOW_MS = {"groove": 110, "fill": 180}
SPEED_DROP = ((85, 8), (125, 5), (170, 2))  # (inter-onset ms below, velocity drop)
BRIGHT_FLOOR = 110        # ride bell and china
BRIGHT_LANES = frozenset({"B", "X"})
GHOST_MAX = 75


class HitLike(Protocol):
    start: float
    lane: str
    velocity: int
    length: float
    role: str
    lo: float
    hi: float


def _beat_level(start: float) -> int:
    frac = start % 1.0
    for level, points in enumerate(((0.0, 1.0), (0.5,), (0.25, 0.75))):
        if any(abs(frac - p) < 1e-6 for p in points):
            return level
    return 3


def _on(value: float, point: float) -> bool:
    return abs(value - point) < 1e-6


def humanize_hits(
    hits: Sequence[HitLike],
    rng: random.Random,
    amount: int = DEFAULT_AMOUNT,
    *,
    bpm: float | None = None,
    bar_beats: float = 4.0,
    flat_kick: bool = False,
) -> list[tuple[float, int]]:
    """(start, velocity) for each hit, in the same order.

    `hits` must be sorted by time. Bar 1 starts at beat 0. Without `bpm` the
    timing stays on the grid and speed rules assume 120 bpm.
    """
    if amount <= 0:
        return [(h.start, h.velocity) for h in hits]

    musical = min(amount, DEFAULT_AMOUNT) / DEFAULT_AMOUNT  # accents saturate at the default
    ms_per_beat = 60000.0 / (bpm or 120.0)
    vel_drift: dict[str, float] = {}
    time_drift: dict[str, float] = {}
    last_on_lane: dict[str, float] = {}
    run_on_lane: dict[str, int] = {}
    kick_count = 0
    out: list[tuple[float, int]] = []

    for hit in hits:
        limb = LIMB.get(hit.lane, "cymbals")
        base = hit.velocity
        ghost = base < 80
        accent = base >= 120
        v = float(base)

        ioi_ms = None
        if hit.lane in last_on_lane:
            ioi_ms = (hit.start - last_on_lane[hit.lane]) * ms_per_beat
        last_on_lane[hit.lane] = hit.start

        steady_kick = flat_kick and limb == "kick"
        if not ghost and not steady_kick:
            if not accent:
                table = CYMBAL_ACCENT if limb == "cymbals" else DRUM_ACCENT
                v += table[_beat_level(hit.start)] * musical
            bar_pos = hit.start / bar_beats
            if _on(bar_pos, round(bar_pos)):
                v += BAR_ACCENT * musical
                if round(bar_pos) % PHRASE_BARS == 0:
                    v += PHRASE_ACCENT * musical
            if hit.role == "fill" and hit.lane in HAND_LANES:
                pos = (hit.start % bar_beats) / bar_beats
                v += (FILL_RAMP[0] + (FILL_RAMP[1] - FILL_RAMP[0]) * pos) * musical
            if not accent and limb in ("snare", "toms", "kick") and ioi_ms is not None:
                v -= next((drop for below, drop in SPEED_DROP if ioi_ms < below), 0) * musical

        # Alternation: weak hand in fast single-lane runs, second foot on the kick.
        if hit.lane == "K":
            if kick_count % 2 and not steady_kick:
                v -= WEAK_STROKE * musical
            kick_count += 1
        elif hit.lane in HAND_LANES:
            fast = ioi_ms is not None and ioi_ms < ALTERNATE_BELOW_MS.get(hit.role, 110)
            run_on_lane[hit.lane] = run_on_lane.get(hit.lane, 0) + 1 if fast else 0
            if run_on_lane[hit.lane] % 2:
                v -= WEAK_STROKE * musical

        if not steady_kick:
            sd = VELOCITY_DRIFT_SD * amount * (0.5 if ghost else 1.0)
            prev = vel_drift.get(limb, 0.0)
            vel_drift[limb] = VELOCITY_RHO * prev + rng.gauss(0, sd * math.sqrt(1 - VELOCITY_RHO**2))
            v += vel_drift[limb] + rng.uniform(-1, 1) * VELOCITY_JITTER * amount

        if hit.lane in BRIGHT_LANES and not ghost:
            v = max(v, BRIGHT_FLOOR)
        if ghost:
            v = min(v, GHOST_MAX)
        velocity = max(1, min(127, round(v)))

        start = hit.start
        if bpm:
            sd_ms = TIMING_SD_MS[limb] * amount / DEFAULT_AMOUNT
            prev = time_drift.get(limb, 0.0)
            drift = TIMING_RHO * prev + rng.gauss(0, 0.8 * sd_ms * math.sqrt(1 - TIMING_RHO**2))
            time_drift[limb] = drift
            offset_ms = drift + rng.gauss(0, 0.35 * sd_ms)
            cap = min(TIMING_CAP_STEP_FRACTION * hit.length * ms_per_beat, TIMING_CAP_MS)
            offset_ms = max(-cap, min(cap, offset_ms))
            start = hit.start + offset_ms / ms_per_beat
            start = max(hit.lo, min(hit.hi - 1e-4, start))
        out.append((round(start, 6), velocity))
    return out
