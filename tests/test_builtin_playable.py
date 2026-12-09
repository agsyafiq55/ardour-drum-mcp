"""Every built-in grid must be playable by one drummer at the top of its bpm range.

Limits come from docs/session-learnings.md: at most 2 hands and 2 feet per step,
a hand no faster than ~90 ms per stroke, kicks no closer than ~85 ms. This is a
stand-in until the engine has its own playability checker (docs/roadmap.md §2).
"""

import pytest

from ardour_drum_mcp.engine.grid import parse_grid
from ardour_drum_mcp.models import Grid
from ardour_drum_mcp.patterns.library import BUILTIN_DIR

HAND_LANES = {"S", "H", "O", "R", "B", "C", "C2", "X", "T1", "T2", "F1", "F2"}
FOOT_LANES = {"K", "P"}
HAND_MIN_MS = 90.0
KICK_MIN_MS = 85.0

# Grids that go past the limits on purpose, with the technique that makes it possible.
# Each one still has to stay within LOOSE_* below.
EXCEPTIONS = {
    "gravity_blast": "one-hand gravity roll (push-pull on the rim), not single strokes",
    "gravity_blast_2bar": "one-hand gravity roll (push-pull on the rim), not single strokes",
    "fill_snare_build_32": "32nd single strokes for one beat at the fast end of the range",
    "bomb_blast": "16th double bass with alternating feet (~130 ms per foot at 230 bpm)",
    "bomb_blast_34": "16th double bass with alternating feet (~130 ms per foot at 230 bpm)",
    "double_bass_16ths": "16th double bass with alternating feet (~158 ms per foot at 190 bpm)",
    "double_bass_16ths_34": "16th double bass with alternating feet (~158 ms per foot at 190 bpm)",
    "double_bass_16ths_snare_23_34": "16th double bass with alternating feet (~158 ms per foot at 190 bpm)",
}
LOOSE_HAND_MIN_MS = 70.0
LOOSE_KICK_MIN_MS = 60.0
ONE_HAND_ROLL_STYLES = {"gravity_blast"}


def _hits(grid: Grid, lanes: set[str], step: int) -> list[str]:
    return [lane for lane in grid.lanes if lane in lanes and grid.lanes[lane][step] != "."]


def max_limbs(grid: Grid) -> tuple[int, int]:
    hands = max(len(_hits(grid, HAND_LANES, i)) for i in range(grid.steps))
    feet = max(len(_hits(grid, FOOT_LANES, i)) for i in range(grid.steps))
    return hands, feet


def min_hand_gap_ms(grid: Grid, bpm: float) -> float:
    """Shortest gap between two strokes of the same hand, looping the pattern.

    Each stroke goes to the hand that has rested longest, which is the best two
    hands can do; simultaneous hits use both hands.
    """
    step_ms = 60000.0 / bpm / grid.steps_per_beat
    events = [(i, len(_hits(grid, HAND_LANES, i))) for i in range(grid.steps)]
    events = [(i, n) for i, n in events if n]
    if not events:
        return float("inf")
    last = [float("-inf"), float("-inf")]
    worst = float("inf")
    for loop in range(2):  # the second pass measures across the loop point
        for i, count in events:
            t = (i + loop * grid.steps) * step_ms
            for hand in sorted(range(2), key=lambda h: last[h])[:count]:
                if loop:
                    worst = min(worst, t - last[hand])
                last[hand] = t
    return worst


def min_kick_gap_ms(grid: Grid, bpm: float) -> float:
    kick = grid.lanes.get("K", "")
    steps = [i for i, cell in enumerate(kick) if cell != "."]
    if len(steps) < 2:
        return float("inf")
    step_ms = 60000.0 / bpm / grid.steps_per_beat
    gaps = [b - a for a, b in zip(steps, steps[1:])] + [steps[0] + grid.steps - steps[-1]]
    return min(gaps) * step_ms


BUILTINS = [parse_grid(p.read_text()) for p in sorted(BUILTIN_DIR.glob("*.txt"))]


@pytest.mark.parametrize("grid", BUILTINS, ids=[g.id for g in BUILTINS])
def test_builtin_is_playable(grid: Grid):
    hands, feet = max_limbs(grid)
    assert hands <= 2, f"{grid.id}: {hands} hand hits at once"
    assert feet <= 2, f"{grid.id}: {feet} foot hits at once"

    bpm = grid.bpm_max
    assert bpm, f"{grid.id}: needs a bpm range to check speed"
    hand_min, kick_min = HAND_MIN_MS, KICK_MIN_MS
    if grid.id in EXCEPTIONS:
        hand_min, kick_min = LOOSE_HAND_MIN_MS, LOOSE_KICK_MIN_MS
    if grid.style not in ONE_HAND_ROLL_STYLES:
        gap = min_hand_gap_ms(grid, bpm)
        assert gap >= hand_min, f"{grid.id}: a hand repeats after {gap:.0f} ms at {bpm} bpm"
    gap = min_kick_gap_ms(grid, bpm)
    assert gap >= kick_min, f"{grid.id}: kicks {gap:.0f} ms apart at {bpm} bpm"


def test_exceptions_are_still_needed():
    """Drop an entry from EXCEPTIONS once its grid meets the normal limits."""
    by_id = {g.id: g for g in BUILTINS}
    for grid_id in EXCEPTIONS:
        grid = by_id[grid_id]
        fast_hands = (
            grid.style in ONE_HAND_ROLL_STYLES or min_hand_gap_ms(grid, grid.bpm_max) < HAND_MIN_MS
        )
        fast_kicks = min_kick_gap_ms(grid, grid.bpm_max) < KICK_MIN_MS
        assert fast_hands or fast_kicks, f"{grid_id} no longer needs an exception"


def test_checker_catches_unplayable():
    beat = ".." * 6  # pads a 4-cell beat to a 4/4 bar of 16 cells
    too_many = parse_grid(
        f"id: t\nstyle: t\nbpm: 100\nS: x...{beat}\nH: x...{beat}\nT1: x...{beat}\nK: x...{beat}\n"
    )
    assert max_limbs(too_many) == (3, 1)
    roll = parse_grid("id: r\nstyle: r\nbpm: 200\nsteps_per_beat: 8\nS: " + "x" * 32 + "\n")
    assert min_hand_gap_ms(roll, 200) == pytest.approx(75.0)
    kicks = parse_grid("id: k\nstyle: k\nbpm: 200\nK: " + "x" * 16 + "\n")
    assert min_kick_gap_ms(kicks, 200) == pytest.approx(75.0)


FILLS = [g for g in BUILTINS if g.kind == "fill"]


def fill_into_crash_gap_ms(fill: Grid, bpm: float) -> float:
    """Gap for the hand that has to reach the crash on the next downbeat.

    After a fill the engine plays only crash + kick on that downbeat (one hand),
    so the hand that rested longest goes to the crash.
    """
    step_ms = 60000.0 / bpm / fill.steps_per_beat
    last = [float("-inf"), float("-inf")]
    for i in range(fill.steps):
        count = len(_hits(fill, HAND_LANES, i))
        for hand in sorted(range(2), key=lambda h: last[h])[:count]:
            last[hand] = i * step_ms
    return fill.steps * step_ms - min(last)


@pytest.mark.parametrize("fill", FILLS, ids=[g.id for g in FILLS])
def test_fill_into_crash_is_playable(fill: Grid):
    limit = LOOSE_HAND_MIN_MS if fill.id in EXCEPTIONS else HAND_MIN_MS
    gap = fill_into_crash_gap_ms(fill, fill.bpm_max)
    assert gap >= limit, f"{fill.id}: {gap:.0f} ms to reach the crash at {fill.bpm_max} bpm"
    kicks = [i for i, cell in enumerate(fill.lanes.get("K", "")) if cell != "."]
    if kicks:  # the crash comes with a kick on the downbeat
        kick_gap = (fill.steps - kicks[-1]) * 60000.0 / fill.bpm_max / fill.steps_per_beat
        assert kick_gap >= (LOOSE_KICK_MIN_MS if fill.id in EXCEPTIONS else KICK_MIN_MS)
