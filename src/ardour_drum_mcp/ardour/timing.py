"""Pure timing math: Ardour BBT positions, tempo maps and note -> event conversion.

Units: "quarters" = quarter-note beats (Ardour's own beat unit, same as Note.start_beats).
Bars are 1-based and may be fractional (bar 2.5 = halfway through bar 2).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence

from ardour_drum_mcp.models import Note, TempoPoint, TimeSig

# Ardour splits every BBT beat into 1920 ticks.
BBT_TICKS_PER_BEAT = 1920
# Ticks per quarter we send when importing notes; 1920 makes 32nds and triplets exact.
IMPORT_TICKS_PER_QUARTER = 1920

DEFAULT_TEMPO = [TempoPoint(1.0, 120.0, TimeSig())]


def bbt_to_bar(bbt: dict, numerator: int) -> float:
    """{"bars": 38, "beats": 3, "ticks": 960} -> 38.83 in 3/4."""
    beats = (bbt.get("beats", 1) - 1) + bbt.get("ticks", 0) / BBT_TICKS_PER_BEAT
    return bbt["bars"] + beats / numerator


def time_sig_at(tempo: Sequence[TempoPoint], bar: float) -> TimeSig:
    current = tempo[0].time_sig if tempo else TimeSig()
    for p in tempo:
        if p.bar <= bar + 1e-9:
            current = p.time_sig
        else:
            break
    return current


def bpm_at(tempo: Sequence[TempoPoint], bar: float) -> float:
    current = tempo[0].bpm if tempo else 120.0
    for p in tempo:
        if p.bar <= bar + 1e-9:
            current = p.bpm
        else:
            break
    return current


def _segments(tempo: Sequence[TempoPoint]):
    """Yield (start_bar, start_quarters, point) for each tempo point."""
    tempo = list(tempo) or DEFAULT_TEMPO
    q = 0.0
    prev = TempoPoint(1.0, tempo[0].bpm, tempo[0].time_sig)
    for p in tempo:
        if p.bar > prev.bar:
            q += (p.bar - prev.bar) * prev.time_sig.beats_per_bar
        yield p.bar, q, p
        prev = p


def bar_to_quarters(bar: float, tempo: Sequence[TempoPoint]) -> float:
    """Quarter notes from the song start (bar 1) to `bar`."""
    start_bar, start_q, point = 1.0, 0.0, (tempo[0] if tempo else DEFAULT_TEMPO[0])
    for b, q, p in _segments(tempo):
        if b <= bar + 1e-9:
            start_bar, start_q, point = b, q, p
    return start_q + (bar - start_bar) * point.time_sig.beats_per_bar


def quarters_to_bar(quarters: float, tempo: Sequence[TempoPoint]) -> float:
    start_bar, start_q, point = 1.0, 0.0, (tempo[0] if tempo else DEFAULT_TEMPO[0])
    for b, q, p in _segments(tempo):
        if q <= quarters + 1e-9:
            start_bar, start_q, point = b, q, p
    return start_bar + (quarters - start_q) / point.time_sig.beats_per_bar


def bar_to_seconds(bar: float, tempo: Sequence[TempoPoint]) -> float:
    """Assumes constant tempo between points (ramps are treated as jumps)."""
    seconds = 0.0
    points = list(tempo) or DEFAULT_TEMPO
    for i, p in enumerate(points):
        seg_end = points[i + 1].bar if i + 1 < len(points) else math.inf
        if bar <= p.bar:
            break
        bars_in_seg = min(bar, seg_end) - max(p.bar, 1.0)
        seconds += bars_in_seg * p.time_sig.beats_per_bar * 60.0 / p.bpm
    return seconds


def _round_meter(beats_per_bar: float) -> TimeSig:
    halves = round(beats_per_bar * 2)
    if halves % 2 == 0:
        return TimeSig(max(1, halves // 2), 4)
    return TimeSig(halves, 8)


def infer_meter(
    positions: Iterable[tuple[dict, int]], sample_rate: float, tempo_bpm: float, tolerance: float = 0.01
) -> tuple[TimeSig, list[str]]:
    """Guess the meter from (bbt, sample) pairs, assuming one constant tempo from bar 1.

    Only positions exactly on a bar line (beat 1, tick 0) past bar 1 are used: there,
    quarters elapsed / (bar - 1) = quarters per bar. Fallback for when the session
    file can't be read; it can't see tempo or meter changes, only flag them.
    """
    warnings: list[str] = []
    samples: dict[int, int] = {}
    for bbt, sample in positions:
        if bbt.get("bars", 1) > 1 and bbt.get("beats", 1) == 1 and bbt.get("ticks", 0) == 0:
            samples.setdefault(sample, bbt["bars"])
    if not samples or sample_rate <= 0 or tempo_bpm <= 0:
        return TimeSig(), ["Couldn't work out the time signature from the session; assuming 4/4."]

    ordered = sorted(samples.items())
    values = [(bar, s / sample_rate * tempo_bpm / 60.0 / (bar - 1)) for s, bar in ordered]
    ref = values[0][1]
    for bar, bpb in values:
        if abs(bpb - ref) > tolerance:
            warnings.append(
                f"Positions stop matching {tempo_bpm:g} bpm around bar {bar}: the tempo or time "
                "signature probably changes there. Using the values from the start of the song."
            )
            break
    ts = _round_meter(ref)
    if abs(ts.beats_per_bar - ref) > tolerance:
        warnings.append(
            f"Bar length ({ref:.3f} quarter notes) isn't a clean time signature; rounded to "
            f"{ts.numerator}/{ts.denominator}."
        )
    return ts, warnings


def notes_to_ardour_events(
    notes: Iterable[Note], time_sig: TimeSig, ticks_per_quarter: int = IMPORT_TICKS_PER_QUARTER
) -> list[dict]:
    """Convert notes (quarters from region start) to Ardour import events.

    `b` counts beats of the meter's note value (eighths in 6/8), but Ardour reads
    `t` in ticks_per_quarter units no matter the meter, so the maths is done in
    integer quarter ticks to avoid float drift.
    """
    bar_ticks = round(time_sig.beats_per_bar * ticks_per_quarter)
    beat_ticks = round(4 / time_sig.denominator * ticks_per_quarter)
    events = []
    for n in sorted(notes, key=lambda n: (n.start_beats, n.pitch)):
        total = round(n.start_beats * ticks_per_quarter)
        in_bar = total % bar_ticks
        ev = {
            "bar": total // bar_ticks + 1,
            "b": in_bar // beat_ticks + 1,
            "t": in_bar % beat_ticks,
            "n": int(n.pitch),
            "v": max(1, min(127, int(n.velocity))),
            "l": round(n.length_beats, 6),
        }
        # Drum mode defaults to channel 10 (0-based 9); only send other channels.
        if n.channel != 9:
            ev["channel"] = n.channel + 1
        events.append(ev)
    return events
