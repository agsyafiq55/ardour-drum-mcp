"""Convert a drum .mid file into a Grid."""

from __future__ import annotations

import math
import re
from pathlib import Path

import mido

from ..kits.loader import KitMap, load_kit
from ..models import LANES, Grid, TimeSig
from .grid import validate_grid

# How far (in beats) an onset may sit from a grid line and still count as on it.
# Big enough for humanized files, small enough to tell 16ths from 32nds (0.125 apart).
_TOLERANCE = 0.04
_ON_GRID_SHARE = 0.9
_CELL_RANK = {"g": 0, "x": 1, "X": 2}


def _cell_for(velocity: int) -> str:
    if velocity >= 115:
        return "X"
    if velocity <= 60:
        return "g"
    return "x"


def _snake_case(text: str) -> str:
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", text)
    return re.sub(r"[^0-9a-zA-Z]+", "_", text).strip("_").lower() or "pattern"


def _lane_for(kits: list[KitMap], pitch: int) -> str | None:
    for kit in kits:
        lane = kit.lane_for(pitch)
        if lane:
            return lane
    return None


def _on_grid_share(onsets: list[float], steps_per_beat: int) -> float:
    on = 0
    for t in onsets:
        scaled = t * steps_per_beat
        if abs(scaled - round(scaled)) / steps_per_beat <= _TOLERANCE:
            on += 1
    return on / len(onsets)


def _guess_steps_per_beat(onsets: list[float]) -> int:
    if not onsets or _on_grid_share(onsets, 4) >= _ON_GRID_SHARE:
        return 4
    if _on_grid_share(onsets, 3) >= _ON_GRID_SHARE:
        return 3
    # 8 already covers the 16th grid and 6 the 8th-triplet grid; ties go to straight 32nds.
    return 6 if _on_grid_share(onsets, 6) > _on_grid_share(onsets, 8) else 8


def midi_to_grid(
    path: str | Path,
    kit: KitMap | None = None,
    steps_per_beat: int | None = None,
    id: str | None = None,
    style: str = "user",
) -> Grid:
    path = Path(path)
    mid = mido.MidiFile(path)
    tpb = mid.ticks_per_beat

    kits = [kit] if kit else [load_kit("gm"), load_kit("muldjord")]
    time_sig: TimeSig | None = None
    hits: list[tuple[float, int, int]] = []  # (beats, pitch, velocity)
    ticks = 0
    for msg in mido.merge_tracks(mid.tracks):
        ticks += msg.time
        if msg.type == "time_signature" and time_sig is None:
            time_sig = TimeSig(msg.numerator, msg.denominator)
        elif msg.type == "note_on" and msg.velocity > 0:
            hits.append((ticks / tpb, msg.note, msg.velocity))
    time_sig = time_sig or TimeSig()
    file_end = ticks / tpb
    bar_beats = time_sig.beats_per_bar

    if steps_per_beat is None:
        steps_per_beat = _guess_steps_per_beat([t for t, _, _ in hits])
    # Odd /8 meters (7/8 = 3.5 beats) need an even step count per beat.
    while not math.isclose(steps_per_beat * bar_beats, round(steps_per_beat * bar_beats)):
        steps_per_beat *= 2

    # Count the bar holding the last hit, plus trailing bars the file clearly
    # covers (end-of-track can overshoot slightly because of note-offs).
    last_hit = max((t for t, _, _ in hits), default=0.0)
    bars = max(1, math.floor(last_hit / bar_beats) + 1, math.floor(file_end / bar_beats + 0.05))
    total_steps = round(steps_per_beat * bar_beats * bars)

    cells: dict[str, list[str]] = {}
    skipped: set[int] = set()
    for beats, pitch, velocity in hits:
        lane = _lane_for(kits, pitch)
        if lane is None:
            skipped.add(pitch)
            continue
        # A note played slightly early for the loop's first downbeat wraps to step 0.
        step = round(beats * steps_per_beat) % total_steps
        row = cells.setdefault(lane, ["."] * total_steps)
        cell = _cell_for(velocity)
        if row[step] == "." or _CELL_RANK[cell] > _CELL_RANK[row[step]]:
            row[step] = cell

    description = f"Imported from {path.name}"
    if skipped:
        description += f"; unmapped notes skipped: {', '.join(map(str, sorted(skipped)))}"

    grid = Grid(
        id=id or _snake_case(path.stem),
        style=style,
        lanes={lane: "".join(cells[lane]) for lane in LANES if lane in cells},
        steps_per_beat=steps_per_beat,
        time_sig=time_sig,
        bars=bars,
        description=description,
        kind="groove",
        source=str(path),
    )
    if not grid.lanes:
        raise ValueError(f"{path}: no drum notes found that match the kit map")
    validate_grid(grid)
    return grid
