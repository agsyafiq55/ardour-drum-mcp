"""Shared data types. Every module talks in these, so keep them stable.

Time units: positions inside the engine are in quarter-note beats ("beats").
Bars are 1-based (bar 1 = song start), matching Ardour's BBT display.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Lane codes used in grids and kit maps.
LANES: tuple[str, ...] = (
    "K",   # kick (kits with two kick samples alternate feet)
    "S",   # snare
    "H",   # hihat closed
    "O",   # hihat open
    "P",   # hihat pedal
    "R",   # ride
    "B",   # ride bell
    "C",   # crash
    "C2",  # second crash
    "X",   # china
    "T1",  # high tom
    "T2",  # mid tom
    "F1",  # floor tom 1
    "F2",  # floor tom 2
)

# Grid cell symbols -> base velocity. "." is a rest.
CELL_VELOCITY: dict[str, int] = {"x": 100, "X": 124, "g": 50}


@dataclass(frozen=True)
class TimeSig:
    numerator: int = 4
    denominator: int = 4

    @property
    def beats_per_bar(self) -> float:
        """Bar length in quarter-note beats (6/8 -> 3.0)."""
        return self.numerator * 4 / self.denominator


@dataclass(frozen=True)
class Note:
    pitch: int
    start_beats: float   # quarter-note beats from the start of the region
    length_beats: float
    velocity: int        # 1-127
    channel: int = 9     # 0-based; 9 = MIDI channel 10 (drums)


@dataclass
class Grid:
    """One drum pattern, parsed from the text format in docs/grid-format.md."""

    id: str
    style: str
    lanes: dict[str, str]          # lane code -> cells, e.g. {"K": "x.x.x.x."}
    steps_per_beat: int = 4        # 4 = 16ths in 4/4, 8 = 32nds, 3/6 = triplets
    time_sig: TimeSig = field(default_factory=TimeSig)
    bars: int = 1
    bpm_min: int | None = None
    bpm_max: int | None = None
    description: str = ""
    tags: list[str] = field(default_factory=list)
    kind: str = "groove"           # "groove" or "fill"
    source: str = "builtin"        # "builtin" or a user pattern dir path

    @property
    def steps(self) -> int:
        return round(self.steps_per_beat * self.time_sig.beats_per_bar * self.bars)


@dataclass(frozen=True)
class Marker:
    name: str
    bar: float                     # 1-based, may be fractional if off-grid


@dataclass(frozen=True)
class TempoPoint:
    bar: float
    bpm: float
    time_sig: TimeSig = TimeSig()


@dataclass(frozen=True)
class RegionSpan:
    name: str
    start_bar: float               # 1-based
    end_bar: float                 # exclusive


@dataclass
class TrackInfo:
    name: str
    kind: str                      # "audio", "midi" or "bus"
    regions: list[RegionSpan] = field(default_factory=list)
    # Notes per bar for MIDI tracks (index 0 = bar 1); empty for audio.
    density: list[int] = field(default_factory=list)


@dataclass
class Section:
    name: str
    start_bar: int                 # 1-based
    bars: int


@dataclass
class SongInfo:
    tempo: list[TempoPoint]
    markers: list[Marker] = field(default_factory=list)
    tracks: list[TrackInfo] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)
    length_bars: int = 0

    # bpm/time_sig describe the song START only; use analysis.tempo_at(song, bar)
    # anywhere the tempo map may change.
    @property
    def bpm(self) -> float:
        return self.tempo[0].bpm if self.tempo else 120.0

    @property
    def time_sig(self) -> TimeSig:
        return self.tempo[0].time_sig if self.tempo else TimeSig()


@dataclass
class SectionRequest:
    """What Claude asks for in one section of generate_drums."""

    start_bar: int
    bars: int
    pattern_id: str | None = None
    style: str | None = None       # used when pattern_id is None
    crash_first: bool = True
    fill_last_bar: bool = False
    fill_id: str | None = None     # specific fill pattern; None = pick one
    # The previous section ended with a fill right before this one. Set by callers
    # that render sections one at a time; render_sections also works it out itself.
    after_fill: bool = False
