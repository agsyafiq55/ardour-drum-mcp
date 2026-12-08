"""Guess song sections from markers or from where regions start and end."""

from __future__ import annotations

import math

from ..models import Section, SongInfo, TempoPoint, TrackInfo

FALLBACK_BLOCK = 8
_FIXED = 10**9  # strength of a boundary that may never be merged away


def _round_bar(bar: float) -> int:
    # round() would send 25.5 to 26 but 24.5 to 24 (banker's rounding).
    return math.floor(bar + 0.5)


def song_length(song: SongInfo) -> int:
    """Song length in bars; falls back to the last region end if length_bars is unset."""
    if song.length_bars > 0:
        return song.length_bars
    ends = [r.end_bar for t in song.tracks for r in t.regions]
    return max(0, math.ceil(max(ends)) - 1) if ends else 0


# ---- tempo map ----


def _tempo_points(song: SongInfo) -> list[tuple[int, TempoPoint]]:
    """Tempo points keyed by whole bar; a later point on the same bar wins."""
    by_bar: dict[int, TempoPoint] = {}
    for point in sorted(song.tempo, key=lambda p: p.bar):
        by_bar[max(1, _round_bar(point.bar))] = point
    if not by_bar:
        by_bar[1] = TempoPoint(1, song.bpm, song.time_sig)
    points = sorted(by_bar.items())
    if points[0][0] > 1:  # nothing before the first point: it applies from bar 1
        points[0] = (1, points[0][1])
    return points


def tempo_at(song: SongInfo, bar: int) -> TempoPoint:
    """The tempo/meter in effect at a bar."""
    current = None
    for start, point in _tempo_points(song):
        if start > bar:
            break
        current = point
    return current or _tempo_points(song)[0][1]


def tempo_segments(song: SongInfo) -> list[tuple[int, int, TempoPoint]]:
    """(first_bar, last_bar, tempo) per tempo-map segment, inclusive, clipped to the song.

    The last segment ends at the song length (or at its own start if the length is unknown).
    """
    length = song_length(song)
    points = [(b, p) for b, p in _tempo_points(song) if length == 0 or b <= length]
    out = []
    for i, (start, point) in enumerate(points):
        last = points[i + 1][0] - 1 if i + 1 < len(points) else max(length, start)
        out.append((start, last, point))
    return out


def tempo_changes_in(song: SongInfo, start_bar: int, bars: int) -> list[tuple[int, TempoPoint]]:
    """Tempo points that start strictly inside the span (not on its first bar)."""
    end = start_bar + bars
    return [(b, p) for b, p in _tempo_points(song) if start_bar < b < end]


# ---- sections ----


def detect_sections(song: SongInfo, min_bars: int = 4, max_bars: int = 16) -> list[Section]:
    """Split the song into sections covering bar 1..length with no gaps or overlaps.

    Every tempo/meter change starts a new section. Inside that, the order of
    preference is user markers, then region start/end points, then plain 8-bar
    blocks. Sections longer than max_bars are split.
    """
    length = song_length(song)
    if length <= 0:
        return []
    end = length + 1  # exclusive
    hard = sorted(b for b, _ in _tempo_points(song) if 1 < b < end)

    groups = _from_markers(song, end, hard)
    if groups is not None:
        return _finish(groups, min_bars, max_bars, numbered=False)

    cuts = _region_cuts(song, end)
    if cuts is not None:
        for bar in hard:
            cuts[bar] = _FIXED
        bars = _merge_short(cuts, min_bars)
        groups = [("", [(a, b - a)]) for a, b in zip(bars, bars[1:])]
        return _finish(groups, min_bars, max_bars, numbered=True)

    groups = []
    for a, b in zip([1] + hard, hard + [end]):
        groups.append(("", _blocks(a, b - a, min_bars)))
    return _finish(groups, min_bars, max_bars, numbered=True)


# A "group" is one named section before splitting: (name, [(start_bar, bars), ...]).
Group = tuple[str, list[tuple[int, int]]]


def _split_at(start: int, bars: int, cuts: list[int]) -> list[tuple[int, int]]:
    edges = [start] + [c for c in cuts if start < c < start + bars] + [start + bars]
    return [(a, b - a) for a, b in zip(edges, edges[1:])]


def _blocks(start: int, bars: int, min_bars: int) -> list[tuple[int, int]]:
    sizes = [FALLBACK_BLOCK] * (bars // FALLBACK_BLOCK)
    rest = bars % FALLBACK_BLOCK
    if rest:
        if rest < min_bars and sizes:
            sizes[-1] += rest
        else:
            sizes.append(rest)
    out = []
    for size in sizes:
        out.append((start, size))
        start += size
    return out


def _from_markers(song: SongInfo, end: int, hard: list[int]) -> list[Group] | None:
    names: dict[int, str] = {}
    for marker in sorted(song.markers, key=lambda m: m.bar):
        bar = _round_bar(marker.bar)
        if 1 <= bar < end and bar not in names:
            names[bar] = marker.name.strip() or f"Marker at bar {bar}"
    if len(names) < 2:
        return None

    starts = sorted(names)
    spans: list[tuple[str, int, int]] = []
    if starts[0] > 1:
        spans.append(("Start", 1, starts[0]))
    spans += [(names[a], a, b) for a, b in zip(starts, starts[1:] + [end])]
    return [(name, _split_at(a, b - a, hard)) for name, a, b in spans]


def _region_cuts(song: SongInfo, end: int) -> dict[int, int] | None:
    """Section boundaries as {bar: strength}; strength = how many region edges land there."""
    has_regions = False
    cuts: dict[int, int] = {}
    for track in song.tracks:
        for region in track.regions:
            has_regions = True
            for edge in (region.start_bar, region.end_bar):
                bar = _round_bar(edge)
                if 1 < bar < end:
                    cuts[bar] = cuts.get(bar, 0) + 1
    if not has_regions:
        return None
    cuts[1] = cuts[end] = _FIXED
    return cuts


def _merge_short(cuts: dict[int, int], min_bars: int) -> list[int]:
    """Drop boundaries until no section is shorter than min_bars.

    Fixed boundaries (song edges, tempo changes) are never dropped, so a short
    section between two of them stays.
    """
    cuts = dict(cuts)
    while True:
        bars = sorted(cuts)
        lengths = [b - a for a, b in zip(bars, bars[1:])]
        # Short sections that still have a boundary we're allowed to remove.
        short = [
            i
            for i, n in enumerate(lengths)
            if n < min_bars and (cuts[bars[i]] < _FIXED or cuts[bars[i + 1]] < _FIXED)
        ]
        if not short:
            return bars
        i = min(short, key=lambda j: (lengths[j], j))

        # Remove the weaker of the section's two boundaries; on a tie, merge
        # into the shorter neighbour.
        def cost(side: int) -> tuple[int, int]:
            bar = bars[i + side]
            neighbour = lengths[i - 1] if side == 0 else lengths[i + 1]
            return (cuts[bar], neighbour)

        side = min((s for s in (0, 1) if cuts[bars[i + s]] < _FIXED), key=cost)
        del cuts[bars[i + side]]


def _chunk_sizes(n: int, min_bars: int, max_bars: int) -> list[int]:
    """Split n bars into as few chunks as possible, each at most max_bars.

    Prefers full chunks of a multiple of 8 (then 4) with the leftover at the end,
    as long as the leftover isn't shorter than min_bars; otherwise splits evenly.
    """
    if n <= max_bars:
        return [n]
    k = math.ceil(n / max_bars)
    for step in (8, 4):
        for size in range(max_bars - max_bars % step, 0, -step):
            last = n - size * (k - 1)
            if min(min_bars, size) <= last <= max_bars:
                return [size] * (k - 1) + [last]
    base, extra = divmod(n, k)
    return [base + 1] * extra + [base] * (k - extra)


def _finish(groups: list[Group], min_bars: int, max_bars: int, numbered: bool) -> list[Section]:
    out: list[Section] = []
    for name, pieces in groups:
        split: list[tuple[int, int]] = []
        for start, bars in pieces:
            for size in _chunk_sizes(bars, min_bars, max_bars):
                split.append((start, size))
                start += size
        for i, (start, bars) in enumerate(split):
            label = name if len(split) == 1 else f"{name} ({i + 1}/{len(split)})"
            out.append(Section(label, start, bars))
    if numbered:
        out = [Section(f"Part {i + 1}", s.start_bar, s.bars) for i, s in enumerate(out)]
    return out


# ---- what's playing ----


def _overlaps(track: TrackInfo, start: int, end: int) -> bool:
    return any(r.start_bar < end and r.end_bar > start for r in track.regions)


def activity(song: SongInfo, section: Section) -> dict:
    """What plays during a section.

    Returns {"audio": [...], "midi": [...], "bus": [...], "midi_density": {name: notes per bar}}.
    Track lists only contain tracks with a region overlapping the section.
    """
    start, end = section.start_bar, section.start_bar + section.bars
    out: dict = {"audio": [], "midi": [], "bus": [], "midi_density": {}}
    for track in song.tracks:
        if not _overlaps(track, start, end):
            continue
        out.setdefault(track.kind, []).append(track.name)
        if track.kind == "midi" and track.density:
            counts = track.density[start - 1 : end - 1]
            out["midi_density"][track.name] = sum(counts) / section.bars
    return out


def track_spans(track: TrackInfo) -> list[tuple[int, int]]:
    """Bars a track plays in, as inclusive (first, last) pairs.

    Touching or overlapping regions are merged; any gap (even part of a bar) splits a span.
    """
    spans: list[list[float]] = []
    for region in sorted(track.regions, key=lambda r: r.start_bar):
        if spans and region.start_bar <= spans[-1][1] + 1e-6:
            spans[-1][1] = max(spans[-1][1], region.end_bar)
        else:
            spans.append([region.start_bar, region.end_bar])
    return [(math.floor(a), max(math.floor(a), math.ceil(b - 1e-6) - 1)) for a, b in spans]


def section_source(song: SongInfo) -> str:
    """Which method detect_sections used, for display."""
    length = song_length(song)
    inside = {_round_bar(m.bar) for m in song.markers if 1 <= _round_bar(m.bar) <= length}
    if len(inside) >= 2:
        return "markers"
    if any(t.regions for t in song.tracks):
        return "region edges"
    return "8-bar blocks"
