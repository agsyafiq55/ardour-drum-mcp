"""Parse and print the text grid format described in docs/grid-format.md."""

from __future__ import annotations

from ..models import CELL_VELOCITY, LANES, Grid, TimeSig

_VALID_CELLS = set(CELL_VELOCITY) | {"."}
_HEADER_KEYS = {"id", "style", "kind", "bpm", "steps_per_beat", "time_sig", "bars", "tags", "description"}


class GridError(ValueError):
    pass


def parse_grid(text: str, source: str = "builtin") -> Grid:
    header: dict[str, str] = {}
    lanes: dict[str, str] = {}

    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            raise GridError(f"line {lineno}: expected 'key: value', got {raw!r}")
        key, value = (part.strip() for part in line.split(":", 1))
        if key in LANES:
            if key in lanes:
                raise GridError(f"line {lineno}: lane {key} defined twice")
            lanes[key] = value.replace(" ", "").replace("|", "")
        else:
            header[key.lower()] = value

    for required in ("id", "style"):
        if required not in header:
            raise GridError(f"missing header '{required}'")
    if not lanes:
        raise GridError(f"{header['id']}: no lanes")
    unknown = set(header) - _HEADER_KEYS
    if unknown:
        raise GridError(f"{header['id']}: unknown header key(s) {sorted(unknown)}")

    try:
        return _build_grid(header, lanes, source)
    except ValueError as e:
        if isinstance(e, GridError):
            raise
        raise GridError(f"{header['id']}: bad header value ({e})") from e


def _build_grid(header: dict[str, str], lanes: dict[str, str], source: str) -> Grid:
    bpm_min = bpm_max = None
    if "bpm" in header:
        lo, _, hi = header["bpm"].partition("-")
        bpm_min = int(lo)
        bpm_max = int(hi) if hi else bpm_min

    time_sig = TimeSig()
    if "time_sig" in header:
        num, _, den = header["time_sig"].partition("/")
        time_sig = TimeSig(int(num), int(den))

    grid = Grid(
        id=header["id"],
        style=header["style"],
        lanes=lanes,
        steps_per_beat=int(header.get("steps_per_beat", 4)),
        time_sig=time_sig,
        bars=int(header.get("bars", 1)),
        bpm_min=bpm_min,
        bpm_max=bpm_max,
        description=header.get("description", ""),
        tags=[t.strip() for t in header.get("tags", "").split(",") if t.strip()],
        kind=header.get("kind", "groove"),
        source=source,
    )
    validate_grid(grid)
    return grid


def validate_grid(grid: Grid) -> None:
    if grid.kind not in ("groove", "fill"):
        raise GridError(f"{grid.id}: kind must be 'groove' or 'fill'")
    if not grid.lanes:
        raise GridError(f"{grid.id}: no lanes")
    exact_steps = grid.steps_per_beat * grid.time_sig.beats_per_bar * grid.bars
    if exact_steps != int(exact_steps):
        raise GridError(
            f"{grid.id}: steps_per_beat {grid.steps_per_beat} doesn't divide a "
            f"{grid.time_sig.numerator}/{grid.time_sig.denominator} bar evenly"
        )
    for lane, cells in grid.lanes.items():
        if lane not in LANES:
            raise GridError(f"{grid.id}: unknown lane {lane}")
        if len(cells) != grid.steps:
            raise GridError(
                f"{grid.id}: lane {lane} has {len(cells)} cells, expected {grid.steps}"
            )
        bad = set(cells) - _VALID_CELLS
        if bad:
            raise GridError(f"{grid.id}: lane {lane} has invalid cells {sorted(bad)}")


def format_grid(grid: Grid, header: bool = True) -> str:
    """Print a grid back as text. Bars are split with '|' so long grids stay readable."""
    lines: list[str] = []
    if header:
        lines += [f"id: {grid.id}", f"style: {grid.style}", f"kind: {grid.kind}"]
        if grid.bpm_min is not None:
            bpm = str(grid.bpm_min) if grid.bpm_min == grid.bpm_max else f"{grid.bpm_min}-{grid.bpm_max}"
            lines.append(f"bpm: {bpm}")
        lines += [
            f"steps_per_beat: {grid.steps_per_beat}",
            f"time_sig: {grid.time_sig.numerator}/{grid.time_sig.denominator}",
            f"bars: {grid.bars}",
        ]
        if grid.tags:
            lines.append(f"tags: {', '.join(grid.tags)}")
        if grid.description:
            lines.append(f"description: {grid.description}")

    per_bar = grid.steps // grid.bars
    width = max(len(lane) for lane in grid.lanes)
    for lane in LANES:  # fixed lane order so output is stable
        if lane not in grid.lanes:
            continue
        cells = grid.lanes[lane]
        bars = "|".join(cells[i : i + per_bar] for i in range(0, len(cells), per_bar))
        lines.append(f"{lane.ljust(width)}: {bars}")
    return "\n".join(lines)
