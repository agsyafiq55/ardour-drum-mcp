"""The humanizer: dynamics and timing that sound played, within safe limits."""

import random
import statistics

import pytest

from ardour_drum_mcp.engine.humanize import TIMING_CAP_STEP_FRACTION, humanize_hits
from ardour_drum_mcp.engine.render import render_grid, render_sections
from ardour_drum_mcp.kits.loader import KitMap
from ardour_drum_mcp.models import Grid, SectionRequest, TimeSig

KIT = KitMap("test", {"K": [36, 35], "S": [38], "H": [42], "B": [53], "T1": [48], "C": [49]})
LANE_OF = {36: "K", 35: "K", 38: "S", 42: "H", 53: "B", 48: "T1", 49: "C"}

# Trad blast with hi-hat on the kick, plus a hat on every off-8th so the hat has on- and off-beats.
BLAST = Grid("blast", "s", {"K": "x." * 8, "S": ".x" * 8, "H": "x" * 16})
ROCK = Grid("rock", "s", {"K": "x...x...x...x...", "S": "....x.......x...", "H": "x.x." * 4})
FILL = Grid("fill", "fill", {"T1": "x" * 16}, kind="fill")


def render(grid, bars=32, bpm=None, seed=1, humanize=6, **kw):
    return render_sections(
        [SectionRequest(start_bar=1, bars=bars, crash_first=False)],
        lambda r: grid,
        lambda r: None,
        KIT,
        TimeSig(4, 4),
        seed=seed,
        humanize=humanize,
        bpm=bpm,
        **kw,
    )


def lane(notes, name):
    return [n for n in notes if LANE_OF[n.pitch] == name]


def grid_pos(beats):
    return round(beats * 4) / 4


def test_zero_is_exactly_the_grid():
    plain = render_grid(ROCK, KIT, bars=4)
    assert render(ROCK, bars=4, bpm=120, humanize=0) == plain


def test_deterministic_per_seed_and_different_across_seeds():
    assert render(BLAST, bpm=200, seed=4) == render(BLAST, bpm=200, seed=4)
    assert render(BLAST, bpm=200, seed=4) != render(BLAST, bpm=200, seed=5)


def test_cymbal_on_beats_louder_than_off_beats():
    hats = lane(render(ROCK, bpm=120), "H")
    on = [n.velocity for n in hats if grid_pos(n.start_beats) % 1 == 0]
    off = [n.velocity for n in hats if grid_pos(n.start_beats) % 1 == 0.5]
    assert statistics.mean(on) > statistics.mean(off) + 4


def test_phrase_starts_are_accented():
    kicks = lane(render(ROCK, bars=64, bpm=120), "K")
    phrase = [n.velocity for n in kicks if grid_pos(n.start_beats) % 16 == 0]
    other_beats = [n.velocity for n in kicks if grid_pos(n.start_beats) % 4 != 0]
    assert statistics.mean(phrase) > statistics.mean(other_beats) + 3


def test_fast_runs_are_softer_than_slow_ones():
    fast = statistics.mean(n.velocity for n in lane(render(BLAST, bpm=240), "S"))
    slow = statistics.mean(n.velocity for n in lane(render(BLAST, bpm=90), "S"))
    assert fast < slow - 1


def test_fill_crescendo():
    notes = render_sections(
        [SectionRequest(start_bar=1, bars=1, crash_first=False, fill_last_bar=True)] * 1,
        lambda r: FILL,
        lambda r: FILL,
        KIT,
        TimeSig(4, 4),
        seed=2,
        humanize=6,
        bpm=140,
    )
    toms = sorted(lane(notes, "T1"), key=lambda n: n.start_beats)
    first_beat = statistics.mean(n.velocity for n in toms[:4])
    last_beat = statistics.mean(n.velocity for n in toms[-4:])
    assert last_beat > first_beat + 5


def test_flat_kick_keeps_kick_velocity():
    kicks = lane(render(BLAST, bpm=200, flat_kick=True), "K")
    assert {n.velocity for n in kicks} == {100}
    # Other limbs are still humanized.
    assert len({n.velocity for n in lane(render(BLAST, bpm=200, flat_kick=True), "S")}) > 3


def test_ride_bell_floor_and_ghost_ceiling():
    grid = Grid("g", "s", {"B": "x." * 8, "S": "g" * 16})
    notes = render(grid, bpm=200, humanize=40)
    assert min(n.velocity for n in lane(notes, "B")) >= 110
    assert max(n.velocity for n in lane(notes, "S")) <= 75


@pytest.mark.parametrize("bpm", [90, 160, 240])
def test_timing_is_small_capped_and_keeps_order(bpm):
    notes = render(BLAST, bpm=bpm, humanize=40)
    step_ms = 60000 / bpm / 4
    cap_ms = TIMING_CAP_STEP_FRACTION * step_ms + 1e-6
    for name in ("K", "S", "H"):
        hits = sorted(lane(notes, name), key=lambda n: n.start_beats)
        offsets = [(n.start_beats - grid_pos(n.start_beats)) * 60000 / bpm for n in hits]
        assert max(abs(o) for o in offsets) <= cap_ms
        # One note per grid step and still in order.
        assert [grid_pos(n.start_beats) for n in hits] == sorted({grid_pos(n.start_beats) for n in hits})
    assert all(0 <= n.start_beats < 32 * 4 for n in notes)


def test_timing_drift_is_correlated_not_white_noise():
    notes = render(BLAST, bars=64, bpm=160)
    hats = sorted(lane(notes, "H"), key=lambda n: n.start_beats)
    offsets = [n.start_beats - grid_pos(n.start_beats) for n in hats]
    mean = statistics.mean(offsets)
    lag1 = sum((a - mean) * (b - mean) for a, b in zip(offsets, offsets[1:]))
    assert lag1 / sum((o - mean) ** 2 for o in offsets) > 0.4
    assert statistics.pstdev(offsets) > 0  # it does move


def test_no_timing_without_bpm():
    notes = render(BLAST, bpm=None)
    assert all(n.start_beats == grid_pos(n.start_beats) for n in notes)
    assert len({n.velocity for n in notes}) > 5


def test_section_start_never_moves_before_the_section():
    notes = render_sections(
        [SectionRequest(start_bar=3, bars=2, crash_first=True)],
        lambda r: BLAST,
        lambda r: None,
        KIT,
        TimeSig(4, 4),
        seed=9,
        humanize=40,
        bpm=200,
    )
    assert min(n.start_beats for n in notes) >= 8.0
    assert max(n.start_beats for n in notes) < 16.0


def test_humanize_hits_zero_returns_input():
    class H:
        def __init__(self, start, lane_name, velocity):
            self.start, self.lane, self.velocity = start, lane_name, velocity
            self.length, self.role, self.lo, self.hi = 0.25, "groove", 0.0, 4.0

    hits = [H(0.0, "K", 100), H(0.5, "S", 124)]
    assert humanize_hits(hits, random.Random(0), 0, bpm=120) == [(0.0, 100), (0.5, 124)]


def test_same_pitch_notes_never_overlap():
    notes = render(BLAST, bpm=240, humanize=40)
    by_pitch = {}
    for n in sorted(notes, key=lambda n: n.start_beats):
        prev = by_pitch.get(n.pitch)
        if prev is not None:
            assert prev.start_beats + prev.length_beats <= n.start_beats
        by_pitch[n.pitch] = n
