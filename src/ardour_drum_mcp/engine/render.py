"""Turn grids into exact-timed MIDI notes."""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass

from ..kits.loader import KitMap
from ..models import CELL_VELOCITY, LANES, Grid, Note, SectionRequest, TimeSig

ACCENT_VELOCITY = CELL_VELOCITY["X"]
# Lanes played with the hands; the rest (K, P) are feet.
HAND_LANES = frozenset({"S", "H", "O", "R", "B", "C", "C2", "X", "T1", "T2", "F1", "F2"})
# Which hand hit survives on the downbeat after a fill when there is no crash.
_AFTER_FILL_PRIORITY = ("C", "C2", "X", "R", "B", "H", "O", "S", "T1", "T2", "F1", "F2")
_LANE_ORDER = {lane: i for i, lane in enumerate(LANES)}
# Positions are rounded so float noise (0.30000000000000004) can't defeat dedup.
_PRECISION = 6


@dataclass(frozen=True)
class _Hit:
    start: float
    lane: str
    velocity: int
    length: float


def note_length(grid: Grid) -> float:
    return min(1 / grid.steps_per_beat, 0.25)


def missing_lanes(grid: Grid, kit: KitMap) -> list[str]:
    """Lanes that have hits in the grid but no note in the kit (they get skipped)."""
    return [
        lane
        for lane in LANES
        if lane in grid.lanes and grid.lanes[lane].strip(".") and not kit.notes.get(lane)
    ]


def _grid_hits(
    grid: Grid, start_beats: float, bars: int, bar_beats: float | None = None
) -> list[_Hit]:
    """Tile the grid over `bars` bars. `bar_beats` is the spacing between bars;
    it defaults to the grid's own bar length. If the song's bar is shorter than
    the grid's, the overhanging steps are dropped."""
    step = 1 / grid.steps_per_beat
    length = note_length(grid)
    steps_per_bar = grid.steps // grid.bars
    if bar_beats is None:
        bar_beats = grid.time_sig.beats_per_bar

    hits: list[_Hit] = []
    for bar in range(bars):
        src = (bar % grid.bars) * steps_per_bar
        bar_start = start_beats + bar * bar_beats
        for lane, cells in grid.lanes.items():
            for i, cell in enumerate(cells[src : src + steps_per_bar]):
                if cell == ".":
                    continue
                offset = i * step
                if offset >= bar_beats - 1e-9:
                    break
                hits.append(
                    _Hit(round(bar_start + offset, _PRECISION), lane, CELL_VELOCITY[cell], length)
                )
    return hits


def _one_hand_on_downbeat(hits: list[_Hit], downbeat: float, crash: bool) -> list[_Hit]:
    """After a fill one hand is still coming off the drums, so the next downbeat
    gets one hand hit: the crash if there is one (added by the caller), otherwise
    the groove's most important hand hit. Feet are left alone."""
    on_beat = [h for h in hits if h.start == downbeat and h.lane in HAND_LANES]
    keep: _Hit | None = None
    if not crash and on_beat:
        keep = min(on_beat, key=lambda h: _AFTER_FILL_PRIORITY.index(h.lane))
    return [h for h in hits if h.start != downbeat or h.lane not in HAND_LANES or h is keep]


def _merge_hits(hits: list[_Hit]) -> list[_Hit]:
    """One hit per lane per position; the loudest wins."""
    best: dict[tuple[float, str], _Hit] = {}
    for hit in hits:
        key = (hit.start, hit.lane)
        if key not in best or hit.velocity > best[key].velocity:
            best[key] = hit
    return sorted(best.values(), key=lambda h: (h.start, _LANE_ORDER[h.lane]))


def _hits_to_notes(
    hits: list[_Hit], kit: KitMap, rng: random.Random | None, humanize: int
) -> list[Note]:
    counters: dict[str, int] = {}
    notes: dict[tuple[int, float], Note] = {}
    for hit in _merge_hits(hits):
        idx = counters.get(hit.lane, 0)
        pitch = kit.pitch_for(hit.lane, idx)
        if pitch is None:
            continue
        counters[hit.lane] = idx + 1

        velocity = hit.velocity
        if rng is not None and humanize > 0:
            velocity += rng.randint(-humanize, humanize)
        velocity = max(1, min(127, velocity))

        # Two lanes can share a pitch in some kits (e.g. C and C2); keep the louder.
        key = (pitch, hit.start)
        if key not in notes or velocity > notes[key].velocity:
            notes[key] = Note(pitch, hit.start, hit.length, velocity)
    return sorted(notes.values(), key=lambda n: (n.start_beats, n.pitch))


def render_grid(
    grid: Grid,
    kit: KitMap,
    start_beats: float = 0.0,
    bars: int | None = None,
    rng: random.Random | None = None,
    humanize: int = 0,
) -> list[Note]:
    """Render a grid as notes, tiled over `bars` bars (default: the grid's own length).

    Lanes the kit doesn't have are skipped; see missing_lanes().
    """
    hits = _grid_hits(grid, start_beats, grid.bars if bars is None else bars)
    return _hits_to_notes(hits, kit, rng, humanize)


def render_sections(
    requests: list[SectionRequest],
    resolve_groove: Callable[[SectionRequest], Grid],
    resolve_fill: Callable[[SectionRequest], Grid | None],
    kit: KitMap,
    time_sig: TimeSig,
    seed: int = 0,
    humanize: int = 6,
) -> list[Note]:
    """Render a whole song. Bar 1 starts at beat 0."""
    bar_beats = time_sig.beats_per_bar
    hits: list[_Hit] = []
    fill_ends: set[float] = set()

    for req in requests:
        if req.bars <= 0:
            continue
        start = (req.start_bar - 1) * bar_beats
        groove = resolve_groove(req)
        fill = resolve_fill(req) if req.fill_last_bar else None

        fill_bars = min(fill.bars, req.bars) if fill else 0
        groove_bars = req.bars - fill_bars
        section: list[_Hit] = []
        if groove_bars:
            section += _grid_hits(groove, start, groove_bars, bar_beats)
        if fill:
            section += _grid_hits(fill, start + groove_bars * bar_beats, fill_bars, bar_beats)
            fill_ends.add(round(start + req.bars * bar_beats, _PRECISION))

        if req.after_fill or round(start, _PRECISION) in fill_ends:
            section = _one_hand_on_downbeat(section, round(start, _PRECISION), req.crash_first)
        if req.crash_first:
            length = note_length(groove if groove_bars else fill)
            section.append(_Hit(round(start, _PRECISION), "C", ACCENT_VELOCITY, length))
            section.append(_Hit(round(start, _PRECISION), "K", ACCENT_VELOCITY, length))
        hits += section

    # Kick alternation and humanize run over the whole song in time order, so
    # feet keep alternating across section boundaries and a seed is reproducible.
    return _hits_to_notes(hits, kit, random.Random(seed), humanize)
