"""Turn grids into exact-timed MIDI notes."""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass

from ..kits.loader import KitMap
from ..models import CELL_VELOCITY, LANES, Grid, Note, SectionRequest, TimeSig
from .humanize import DEFAULT_AMOUNT, HAND_LANES, humanize_hits

ACCENT_VELOCITY = CELL_VELOCITY["X"]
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
    role: str = "groove"          # "groove" or "fill"
    lo: float = 0.0               # section span: humanized timing stays inside it
    hi: float = float("inf")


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
    grid: Grid,
    start_beats: float,
    bars: int,
    bar_beats: float | None = None,
    span: tuple[float, float] | None = None,
) -> list[_Hit]:
    """Tile the grid over `bars` bars. `bar_beats` is the spacing between bars;
    it defaults to the grid's own bar length. If the song's bar is shorter than
    the grid's, the overhanging steps are dropped."""
    step = 1 / grid.steps_per_beat
    length = note_length(grid)
    steps_per_bar = grid.steps // grid.bars
    if bar_beats is None:
        bar_beats = grid.time_sig.beats_per_bar
    lo, hi = span if span else (start_beats, start_beats + bars * bar_beats)
    role = "fill" if grid.kind == "fill" else "groove"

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
                    _Hit(
                        round(bar_start + offset, _PRECISION),
                        lane,
                        CELL_VELOCITY[cell],
                        length,
                        role,
                        lo,
                        hi,
                    )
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
    hits: list[_Hit],
    kit: KitMap,
    rng: random.Random | None,
    humanize: int,
    bpm: float | None = None,
    bar_beats: float = 4.0,
    flat_kick: bool = False,
) -> list[Note]:
    merged = _merge_hits(hits)
    if rng is not None and humanize > 0:
        shaped = humanize_hits(
            merged, rng, humanize, bpm=bpm, bar_beats=bar_beats, flat_kick=flat_kick
        )
    else:
        shaped = [(h.start, h.velocity) for h in merged]

    counters: dict[str, int] = {}
    notes: dict[tuple[int, float], Note] = {}
    for hit, (start, velocity) in zip(merged, shaped):
        idx = counters.get(hit.lane, 0)
        pitch = kit.pitch_for(hit.lane, idx)
        if pitch is None:
            continue
        counters[hit.lane] = idx + 1
        velocity = max(1, min(127, velocity))

        # Two lanes can share a pitch in some kits (e.g. C and C2); keep the louder.
        # Keyed on the grid position, so humanized timing can't split them in two.
        key = (pitch, hit.start)
        if key not in notes or velocity > notes[key].velocity:
            notes[key] = Note(pitch, start, hit.length, velocity)
    return _no_overlaps(sorted(notes.values(), key=lambda n: (n.start_beats, n.pitch)))


def _no_overlaps(notes: list[Note]) -> list[Note]:
    """End each note before the next one on the same pitch starts. Humanized
    timing can pull two neighbours a few ms into each other, and overlapping
    same-pitch notes get trimmed or merged by DAWs."""
    out: list[Note] = []
    next_start: dict[int, float] = {}
    for note in reversed(notes):
        nxt = next_start.get(note.pitch)
        if nxt is not None and note.start_beats + note.length_beats > nxt:
            gap = max(nxt - note.start_beats, 1e-3)
            note = Note(note.pitch, note.start_beats, round(gap * 0.9, 6), note.velocity, note.channel)
        next_start[note.pitch] = note.start_beats
        out.append(note)
    return out[::-1]


def render_grid(
    grid: Grid,
    kit: KitMap,
    start_beats: float = 0.0,
    bars: int | None = None,
    rng: random.Random | None = None,
    humanize: int = 0,
    bpm: float | None = None,
    flat_kick: bool = False,
) -> list[Note]:
    """Render a grid as notes, tiled over `bars` bars (default: the grid's own length).

    Lanes the kit doesn't have are skipped; see missing_lanes(). With `humanize`
    and an `rng`, dynamics are shaped (and timing too when `bpm` is given).
    """
    hits = _grid_hits(grid, start_beats, grid.bars if bars is None else bars)
    return _hits_to_notes(
        hits, kit, rng, humanize, bpm, grid.time_sig.beats_per_bar, flat_kick
    )


def render_sections(
    requests: list[SectionRequest],
    resolve_groove: Callable[[SectionRequest], Grid],
    resolve_fill: Callable[[SectionRequest], Grid | None],
    kit: KitMap,
    time_sig: TimeSig,
    seed: int = 0,
    humanize: int = DEFAULT_AMOUNT,
    bpm: float | None = None,
    flat_kick: bool = False,
) -> list[Note]:
    """Render a whole song. Bar 1 starts at beat 0.

    `humanize` is the amount (0 = exactly on the grid); `bpm` turns on timing
    humanize; `flat_kick` keeps kick velocity steady (modern metal sound)."""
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
        span = (start, start + req.bars * bar_beats)
        if groove_bars:
            section += _grid_hits(groove, start, groove_bars, bar_beats, span)
        if fill:
            section += _grid_hits(fill, start + groove_bars * bar_beats, fill_bars, bar_beats, span)
            fill_ends.add(round(start + req.bars * bar_beats, _PRECISION))

        if req.after_fill or round(start, _PRECISION) in fill_ends:
            section = _one_hand_on_downbeat(section, round(start, _PRECISION), req.crash_first)
        if req.crash_first:
            length = note_length(groove if groove_bars else fill)
            for lane in ("C", "K"):
                section.append(_Hit(round(start, _PRECISION), lane, ACCENT_VELOCITY, length, "groove", *span))
        hits += section

    # Kick alternation and humanize run over the whole song in time order, so
    # feet keep alternating across section boundaries and a seed is reproducible.
    return _hits_to_notes(hits, kit, random.Random(seed), humanize, bpm, bar_beats, flat_kick)
