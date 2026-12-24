"""The MCP server: tools Claude calls to look at the song and write drums into Ardour."""

from __future__ import annotations

import logging
import math
import random
from collections.abc import Callable
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from .analysis import (
    activity,
    detect_sections,
    section_source,
    song_length,
    tempo_at,
    tempo_changes_in,
    tempo_segments,
    track_spans,
)
from .ardour.client import ArdourClient, ArdourError
from .engine.grid import format_grid
from .engine.render import missing_lanes, render_sections
from .kits.loader import DEFAULT_KIT, KitMap, load_kit
from .mixing.tools import INSTRUCTIONS as MIXING_INSTRUCTIONS
from .mixing.tools import add_mixing_tools
from .models import LANES, Grid, Note, SectionRequest, SongInfo, TimeSig
from .patterns.library import PatternLibrary, parse_time_sig

log = logging.getLogger(__name__)

DEFAULT_TRACK = "AI Drums"
REGION_NAME = "AI drums"

INSTRUCTIONS = """\
Writes MIDI drum parts for the Ardour session that is open right now, and checks and improves its mix.

Drums:
1. song_overview: tempo map, tracks, and suggested sections with what plays in each.
2. Pick a groove per section with list_patterns / get_pattern (or just a style and
   let generate_drums choose). Sparse sections (one guitar, intro, outro) usually
   want a lighter beat; full sections can take blasts. Use crashes on section
   starts and fills in the last bar before a change.
3. generate_drums(write=False) to preview. Show the preview to the user.
4. Only after the user confirms, call generate_drums(write=True) with the same arguments.

Sections can't cross a time-signature change; split them at the change bar.
Writes go to a separate MIDI track (default "AI Drums"), one region per section.
The user has to put a drum plugin (e.g. DrumGizmo) on that track to hear it.
Never write to the user's own drum track unless they ask for that by name.
"""


class SectionSpec(BaseModel):
    """One section of the drum part."""

    start_bar: int = Field(ge=1, description="First bar, 1-based like Ardour's bar display")
    bars: int = Field(ge=1, description="Number of bars")
    pattern_id: str | None = Field(None, description="Groove pattern id from list_patterns")
    style: str | None = Field(None, description="Used when pattern_id is empty: pick a groove of this style")
    crash_first: bool = Field(True, description="Crash + kick on the first beat")
    fill_last_bar: bool = Field(False, description="Replace the end of the section with a fill")
    fill_id: str | None = Field(None, description="Specific fill pattern; empty = pick one")


# ---- formatting helpers ----


def fmt_ts(ts: TimeSig) -> str:
    return f"{ts.numerator}/{ts.denominator}"


def fmt_num(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else f"{x:g}"


def fmt_bars(first: int, last: int) -> str:
    return str(first) if first == last else f"{first}-{last}"


def to_time_sig(text: str) -> TimeSig:
    try:
        return parse_time_sig(text)
    except ValueError as exc:
        raise ToolError(str(exc)) from None


def tempo_map_line(song: SongInfo) -> str:
    parts = []
    for i, (first, last, point) in enumerate(tempo_segments(song)):
        bars = f"bars {fmt_bars(first, last)}" if i == 0 else fmt_bars(first, last)
        parts.append(f"{bars}: {fmt_ts(point.time_sig)} @{fmt_num(point.bpm)}")
    return " | ".join(parts)


def bpm_range(grid: Grid) -> str:
    if grid.bpm_min is None:
        return "any bpm"
    if grid.bpm_min == grid.bpm_max:
        return f"{grid.bpm_min}bpm"
    return f"{grid.bpm_min}-{grid.bpm_max}bpm"


def bpm_fits(grid: Grid, bpm: float) -> bool:
    if grid.bpm_min is None:
        return True
    hi = grid.bpm_max if grid.bpm_max is not None else grid.bpm_min
    return grid.bpm_min <= bpm <= hi


def first_bar_text(grid: Grid, ts: TimeSig) -> str:
    """The grid's first bar cut (or padded) to the section's bar length, one line per lane."""
    per_bar = grid.steps // grid.bars
    fits = max(1, math.ceil(ts.beats_per_bar * grid.steps_per_beat - 1e-9))
    width = max(len(lane) for lane in grid.lanes)
    lines = []
    for lane in LANES:
        if lane not in grid.lanes:
            continue
        cells = grid.lanes[lane][:per_bar][:fits].ljust(fits, ".")
        beats = [cells[i : i + grid.steps_per_beat] for i in range(0, fits, grid.steps_per_beat)]
        lines.append(f"{lane.ljust(width)}: {'|'.join(beats)}")
    return "\n".join(lines)


def meter_warning(grid: Grid, ts: TimeSig, where: str) -> str | None:
    if grid.time_sig == ts:
        return None
    diff = grid.time_sig.beats_per_bar - ts.beats_per_bar
    beats = f"{fmt_num(abs(diff))} beat" + ("" if abs(diff) == 1 else "s")
    if diff > 0:
        effect = f"the last {beats} of each pattern bar get dropped"
    else:
        effect = f"each bar ends with {beats} of silence"
    return (
        f"{grid.id} is a {fmt_ts(grid.time_sig)} pattern but {where} is {fmt_ts(ts)}: {effect}. "
        f"A {fmt_ts(ts)} pattern would fit better."
    )


# ---- the server ----


class _Planned:
    """One validated section, ready to render."""

    def __init__(self, spec: SectionSpec, index: int, bpm: float, ts: TimeSig):
        self.spec = spec
        self.index = index
        self.bpm = bpm
        self.ts = ts
        self.groove: Grid | None = None
        self.fill: Grid | None = None
        self.notes: list[Note] = []
        self.warnings: list[str] = []

    @property
    def last_bar(self) -> int:
        return self.spec.start_bar + self.spec.bars - 1


def build_server(
    make_client: Callable[[], Any] = ArdourClient,
    library: PatternLibrary | None = None,
    kit: KitMap | None = None,
) -> MCPServer:
    state: dict[str, Any] = {"library": library, "kit": kit, "kit_note": None}

    def get_library(reload: bool = False) -> PatternLibrary:
        if state["library"] is None or reload:
            state["library"] = PatternLibrary()
        return state["library"]

    get_library()
    if kit is None:
        try:
            state["kit"] = load_kit()
        except (ValueError, OSError) as exc:
            # A bad DRUM_KIT setting shouldn't stop the server from starting.
            state["kit"] = load_kit(DEFAULT_KIT)
            state["kit_note"] = f"Couldn't load the configured kit ({exc}); using {DEFAULT_KIT!r}."
            log.warning(state["kit_note"])

    server = MCPServer("ardour-drums", instructions=INSTRUCTIONS + MIXING_INSTRUCTIONS)

    @server.tool(structured_output=False)
    async def song_overview(include_density: bool = True) -> str:
        """Summarise the open Ardour session: tempo map, length, markers, which bars
        each track has regions in, and suggested sections with what plays in each.
        Set include_density=False for a faster call (skips counting MIDI notes)."""
        try:
            async with make_client() as client:
                song = await client.song_info(density=include_density)
                warnings = list(client.warnings)
        except ArdourError as exc:
            raise ToolError(str(exc)) from None
        return _overview_text(song, warnings, get_library())

    @server.tool(structured_output=False)
    def list_patterns(
        style: str | None = None,
        bpm: int | None = None,
        kind: str | None = None,
        time_sig: str | None = None,
        reload: bool = False,
    ) -> str:
        """List drum patterns, one per line: id, style, bpm range, length, meter (if not 4/4), description.

        Filters: style (e.g. "traditional_blast"), bpm (only patterns whose range
        includes it), kind ("groove" or "fill"), time_sig (e.g. "3/4").
        reload=True re-reads the pattern folders (after adding files)."""
        lib = get_library(reload)
        ts = to_time_sig(time_sig) if time_sig else None
        grids = lib.list(style=style, bpm=bpm, kind=kind, time_sig=ts)

        filters = [f"{k}={v}" for k, v in (("style", style), ("bpm", bpm), ("kind", kind), ("time_sig", time_sig)) if v]
        lines = [f"{len(grids)} pattern(s)" + (f" ({', '.join(filters)})" if filters else "") + ":"]
        lines += [f"  {lib.summary_line(g)}" for g in grids]
        if not grids:
            lines.append("  (none match)")
        lines.append(f"Styles: {', '.join(lib.styles())}")
        if ts is not None:
            in_meter = sorted({g.style for g in lib.list(time_sig=ts)})
            lines.append(f"Styles with {fmt_ts(ts)} patterns: {', '.join(in_meter) or 'none'}")
        if lib.errors:
            lines.append("Pattern load errors:")
            lines += [f"  - {e}" for e in lib.errors]
        return "\n".join(lines)

    @server.tool(structured_output=False)
    def get_pattern(pattern_id: str) -> str:
        """Show one pattern as a text grid. Lanes: K kick, S snare, H/O/P hihat
        closed/open/pedal, R ride, B ride bell, C/C2 crash, X china, T1/T2 toms,
        F1/F2 floor toms. Cells: x hit, X accent, g ghost, . rest; '|' splits bars."""
        try:
            return format_grid(get_library().get(pattern_id))
        except KeyError as exc:
            raise ToolError(exc.args[0]) from None

    @server.tool(structured_output=False)
    async def generate_drums(
        sections: list[SectionSpec],
        track: str = DEFAULT_TRACK,
        write: bool = False,
        seed: int = 0,
        humanize: Annotated[int, Field(ge=0, le=40)] = 6,
        kit: str | None = None,
        flat_kick: bool = False,
    ) -> str:
        """Build a drum part from a list of sections and preview it; write=True puts it in Ardour.

        Each section: start_bar, bars, and pattern_id (or style), plus crash_first,
        fill_last_bar, fill_id. Sections must be sorted, must not overlap, and must
        not cross a time-signature change. Gaps between sections stay silent.
        Always preview (write=False) and get the user's OK before write=True.
        Writing creates one MIDI region per section on `track` (created if missing).
        seed changes humanize and tie-breaks between equally good patterns.
        humanize is how played it sounds: 0 = exactly on the grid; 6 (default) =
        accents on beats and phrase starts, fills that grow, softer fast runs,
        weak-hand/second-foot strokes, and slow per-limb drift in velocity and
        timing (about +/-2-4 ms); higher = looser. flat_kick=True keeps kick
        velocity steady (modern, triggered sound). kit is a kit name or path
        (default from DRUM_KIT)."""
        lib = get_library()
        _check_specs(sections, lib)
        kit_map = _resolve_kit(kit) if kit else state["kit"]

        try:
            async with make_client() as client:
                song = await client.song_info(density=False)
                plan = _plan(sections, song, lib, kit_map, seed, humanize, flat_kick)
                lines = _preview_lines(plan, song, kit_map, state["kit_note"])
                lines.insert(2, _humanize_line(humanize, flat_kick))
                if write:
                    lines += await _write(client, plan, song, track)
                lines += [f"Warning: {w}" for w in client.warnings]
        except ArdourError as exc:
            raise ToolError(str(exc)) from None
        return "\n".join(lines)

    add_mixing_tools(server, make_client)
    return server


def _resolve_kit(spec: str) -> KitMap:
    try:
        return load_kit(spec)
    except (ValueError, OSError) as exc:
        raise ToolError(f"Couldn't load kit {spec!r}: {exc}") from None


def _check_specs(specs: list[SectionSpec], lib: PatternLibrary) -> None:
    """Checks that don't need the song: order, overlap, known pattern ids."""
    if not specs:
        raise ToolError("sections is empty; give at least one section")
    errors: list[str] = []
    prev: SectionSpec | None = None
    for spec in specs:
        span = f"bars {fmt_bars(spec.start_bar, spec.start_bar + spec.bars - 1)}"
        if prev is not None:
            prev_end = prev.start_bar + prev.bars - 1
            if spec.start_bar <= prev_end:
                errors.append(
                    f"{span} overlaps or comes before bars {fmt_bars(prev.start_bar, prev_end)}; "
                    "sections must be sorted and must not overlap"
                )
        if not spec.pattern_id and not spec.style:
            errors.append(f"{span}: give a pattern_id or a style")
        for pid in (spec.pattern_id, spec.fill_id if spec.fill_last_bar else None):
            if pid:
                try:
                    lib.get(pid)
                except KeyError as exc:
                    errors.append(f"{span}: {exc.args[0]}")
        prev = spec
    if errors:
        raise ToolError("Can't generate:\n" + "\n".join(f"- {e}" for e in errors))


def _plan(
    specs: list[SectionSpec],
    song: SongInfo,
    lib: PatternLibrary,
    kit: KitMap,
    seed: int,
    humanize: int,
    flat_kick: bool = False,
) -> list[_Planned]:
    rng = random.Random(seed)
    picked: dict[tuple, Grid] = {}  # same style + tempo + meter -> same pattern within a call
    errors: list[str] = []
    plan: list[_Planned] = []

    for i, spec in enumerate(specs):
        tempo = tempo_at(song, spec.start_bar)
        item = _Planned(spec, i, tempo.bpm, tempo.time_sig)
        where = f"bars {fmt_bars(spec.start_bar, item.last_bar)}"
        plan.append(item)

        changes = tempo_changes_in(song, spec.start_bar, spec.bars)
        meter_change = next((b for b, p in changes if p.time_sig != tempo.time_sig), None)
        if meter_change is not None:
            new_ts = tempo_at(song, meter_change).time_sig
            errors.append(
                f"{where} crosses a time-signature change at bar {meter_change} "
                f"({fmt_ts(tempo.time_sig)} -> {fmt_ts(new_ts)}). Split it there: "
                f"bars {fmt_bars(spec.start_bar, meter_change - 1)} and bars {fmt_bars(meter_change, item.last_bar)}."
            )
            continue
        for bar, point in changes:
            item.warnings.append(
                f"tempo changes to {fmt_num(point.bpm)} at bar {bar}; pattern chosen for {fmt_num(tempo.bpm)}"
            )

        def choose(style: str, kind: str) -> Grid:
            key = (style, kind, tempo.bpm, tempo.time_sig)
            if key not in picked:
                picked[key] = lib.pick(style, bpm=tempo.bpm, kind=kind, rng=rng, time_sig=tempo.time_sig)
            return picked[key]

        try:
            item.groove = lib.get(spec.pattern_id) if spec.pattern_id else choose(spec.style, "groove")
            if spec.fill_last_bar:
                item.fill = lib.get(spec.fill_id) if spec.fill_id else choose("fill", "fill")
        except KeyError as exc:
            errors.append(f"{where}: {exc.args[0]}")
            continue

        for grid in (item.groove, item.fill):
            if grid is None:
                continue
            if not bpm_fits(grid, tempo.bpm):
                item.warnings.append(
                    f"song is {fmt_num(tempo.bpm)} bpm here, outside {grid.id}'s {bpm_range(grid)} range"
                )
            if warning := meter_warning(grid, tempo.time_sig, where):
                item.warnings.append(warning)
            if missing := missing_lanes(grid, kit):
                item.warnings.append(
                    f"kit {kit.name!r} has no note for lane(s) {', '.join(missing)} in {grid.id}; those hits are skipped"
                )

    if errors:
        raise ToolError("Can't generate:\n" + "\n".join(f"- {e}" for e in errors))

    length = song_length(song)
    prev: _Planned | None = None
    for item in plan:
        if length and item.last_bar > length:
            item.warnings.append(f"runs past the end of the song (bar {length})")
        groove, fill = item.groove, item.fill
        # start_bar=1 so the notes come out relative to the section start (beat 0).
        request = SectionRequest(
            start_bar=1,
            bars=item.spec.bars,
            crash_first=item.spec.crash_first,
            fill_last_bar=fill is not None,
            after_fill=prev is not None
            and prev.fill is not None
            and prev.last_bar + 1 == item.spec.start_bar,
        )
        prev = item
        item.notes = render_sections(
            [request],
            lambda _r, g=groove: g,
            lambda _r, f=fill: f,
            kit,
            item.ts,
            seed=seed + item.index,
            humanize=humanize,
            bpm=item.bpm,
            flat_kick=flat_kick,
        )
    return plan


def _humanize_line(humanize: int, flat_kick: bool) -> str:
    if humanize <= 0:
        return "Humanize: off (exactly on the grid, grid velocities)"
    kick = ", kick velocity flat" if flat_kick else ""
    return f"Humanize: {humanize} (accents, fill crescendos, per-limb drift in velocity and timing{kick})"


def _preview_lines(plan: list[_Planned], song: SongInfo, kit: KitMap, kit_note: str | None) -> list[str]:
    lines = [f"Tempo map: {tempo_map_line(song)}", f"Kit: {kit.name}"]
    if kit_note:
        lines.append(kit_note)
    lines.append("Sections:")
    prev_last: int | None = None
    for item in plan:
        spec, groove, fill = item.spec, item.groove, item.fill
        if prev_last is not None and spec.start_bar > prev_last + 1:
            lines.append(f"  (bars {fmt_bars(prev_last + 1, spec.start_bar - 1)} left empty)")
        parts = [
            f"  bars {fmt_bars(spec.start_bar, item.last_bar)} ({spec.bars}) "
            f"{fmt_ts(item.ts)} @{fmt_num(item.bpm)}: {groove.id} [{groove.style} {bpm_range(groove)}]"
        ]
        if spec.crash_first:
            parts.append(f"crash on {spec.start_bar}")
        if fill is not None:
            fill_bars = min(fill.bars, spec.bars)
            parts.append(f"fill {fill.id} in bar{'s' if fill_bars > 1 else ''} {fmt_bars(item.last_bar - fill_bars + 1, item.last_bar)}")
        lines.append(", ".join(parts))
        lines += [f"    ! {w}" for w in item.warnings]
        prev_last = item.last_bar

    total = sum(len(item.notes) for item in plan)
    lines.append(f"Total: {total} notes in {len(plan)} section(s), bars {plan[0].spec.start_bar}-{plan[-1].last_bar}.")

    lines.append("First bar of each pattern, as it fits the section's meter ('|' = quarter note):")
    shown: set[tuple[str, TimeSig]] = set()
    for item in plan:
        for grid in (item.groove, item.fill):
            if grid is None or (grid.id, item.ts) in shown:
                continue
            shown.add((grid.id, item.ts))
            lines.append(f"{grid.id} in {fmt_ts(item.ts)}:")
            lines.append(first_bar_text(grid, item.ts))
    return lines


async def _write(client: Any, plan: list[_Planned], song: SongInfo, track: str) -> list[str]:
    existing = next((t for t in song.tracks if t.name == track), None)
    track_id, created = await client.ensure_midi_track(track)
    lines = [
        f"Wrote to track {track!r}"
        + (" (new track: put a drum plugin like DrumGizmo on it so it makes sound)." if created else ".")
    ]
    for item in plan:
        await client.write_notes(
            track_id, item.spec.start_bar, item.spec.bars, item.notes, item.ts, name=REGION_NAME
        )
        lines.append(
            f"  region bars {fmt_bars(item.spec.start_bar, item.last_bar)} "
            f"({fmt_ts(item.ts)}): {len(item.notes)} notes"
        )

    if existing is not None and not created:
        first, last = plan[0].spec.start_bar, plan[-1].last_bar
        overlap = [(a, b) for a, b in track_spans(existing) if a <= last and b >= first]
        if overlap:
            spans = ", ".join(fmt_bars(a, b) for a, b in overlap)
            lines.append(
                f"Note: {track!r} already had regions in bars {spans}. The new regions sit on top "
                "of them; delete or mute the old ones in Ardour if these replace them."
            )
    return lines


def _overview_text(song: SongInfo, warnings: list[str], lib: PatternLibrary) -> str:
    length = song_length(song)
    lines = [f"Tempo map: {tempo_map_line(song)}", f"Length: {length} bars"]

    markers = sorted(song.markers, key=lambda m: m.bar)
    if markers:
        lines.append("Markers: " + ", ".join(f"{m.name} @ bar {fmt_num(round(m.bar, 2))}" for m in markers))
    else:
        lines.append("Markers: none")

    lines.append("Tracks (bars with regions):")
    for track in song.tracks:
        spans = track_spans(track)
        where = ", ".join(fmt_bars(a, b) for a, b in spans) if spans else "no regions"
        lines.append(f"  {track.name} ({track.kind}): {where}")

    sections = detect_sections(song)
    lines.append(f"Suggested sections (from {section_source(song)}; tempo/meter changes always split):")
    for section in sections:
        tempo = tempo_at(song, section.start_bar)
        last = section.start_bar + section.bars - 1
        act = activity(song, section)
        playing = []
        for kind in ("audio", "midi", "bus"):
            names = act.get(kind) or []
            if kind == "midi":
                names = [
                    f"{n} {act['midi_density'][n]:.0f}/bar" if n in act["midi_density"] else n
                    for n in names
                ]
            if names:
                playing.append(f"{kind}: {', '.join(names)}")
        lines.append(
            f"  {section.name}: bars {fmt_bars(section.start_bar, last)} ({section.bars}) "
            f"{fmt_ts(tempo.time_sig)} @{fmt_num(tempo.bpm)} | "
            + (" | ".join(playing) if playing else "nothing playing")
        )

    meters = sorted({p.time_sig for _, _, p in tempo_segments(song)}, key=lambda t: (t.numerator, t.denominator))
    counts = []
    for ts in meters:
        grooves = len(lib.list(kind="groove", time_sig=ts))
        fills = len(lib.list(kind="fill", time_sig=ts))
        counts.append(f"{fmt_ts(ts)}: {grooves} grooves, {fills} fills")
    lines.append("Patterns available per meter: " + "; ".join(counts))

    if warnings:
        lines.append("Warnings:")
        lines += [f"  - {w}" for w in warnings]
    return "\n".join(lines)


server = build_server()
