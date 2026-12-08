"""Read the tempo map from Ardour's saved session file (.ardour XML).

Ardour's MCP server only reports the first tempo, so tempo and meter changes
have to come from the file. It's the last *saved* state, not what's on screen.
"""

from __future__ import annotations

import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from ardour_drum_mcp.models import TempoPoint, TimeSig
from ardour_drum_mcp.ardour.timing import BBT_TICKS_PER_BEAT

ENV_SESSION_FILE = "ARDOUR_SESSION_FILE"
ARDOUR_VERSIONS = (9, 8)


def default_config_dirs() -> list[Path]:
    """Folders that may hold Ardour's `recent` file, newest Ardour first."""
    home = Path.home()
    if sys.platform == "darwin":
        bases = [home / "Library" / "Preferences"]
        names = [f"Ardour{v}" for v in ARDOUR_VERSIONS]
    elif sys.platform == "win32":
        bases = [Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))]
        names = [f"Ardour{v}" for v in ARDOUR_VERSIONS]
    else:
        bases = [Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")]
        names = [f"ardour{v}" for v in ARDOUR_VERSIONS]
    return [b / n for b in bases for n in names]


def find_session_file(session_name: str, config_dirs: list[Path] | None = None) -> Path | None:
    """Find `<folder>/<name>.ardour` for the open session.

    $ARDOUR_SESSION_FILE wins. Otherwise Ardour's `recent` file is searched: it
    alternates lines (session name, session folder), most recent first. The same
    name can appear with several folders (copied sessions), so the first entry
    whose .ardour file actually exists is used.
    """
    env = os.environ.get(ENV_SESSION_FILE)
    if env:
        return Path(env).expanduser()
    for d in config_dirs if config_dirs is not None else default_config_dirs():
        recent = d / "recent"
        try:
            lines = [ln.rstrip("\r\n") for ln in recent.read_text(encoding="utf-8").splitlines()]
        except OSError:
            continue
        for name, folder in zip(lines[0::2], lines[1::2]):
            if name == session_name:
                path = _session_file_in(Path(folder), name)
                if path:
                    return path
    return None


def _session_file_in(folder: Path, name: str) -> Path | None:
    # A copied/renamed session keeps its internal name but its .ardour file may be
    # renamed, so fall back to the newest .ardour in the folder. Stopping at the
    # first (most recent) folder matters: older entries with the same name are
    # usually the original project, not the one that's open.
    exact = folder / f"{name}.ardour"
    if exact.is_file():
        return exact
    others = sorted(folder.glob("*.ardour"), key=lambda p: p.stat().st_mtime, reverse=True)
    return others[0] if others else None


def _bbt(text: str) -> tuple[int, int, int]:
    bars, beats, ticks = (int(x) for x in text.split("|"))
    return bars, beats, ticks


def parse_tempo_map(path: str | Path, warnings: list[str] | None = None) -> list[TempoPoint]:
    """Tempo and meter changes as TempoPoints (bar, quarter-note bpm, meter), sorted by bar.

    Raises ValueError if the file has no usable <TempoMap>. Notes about odd maps
    (ramps, changes off beat 1) are appended to `warnings` if given.
    """
    warnings = warnings if warnings is not None else []
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    # Session files can be megabytes; only the <TempoMap> block is needed.
    m = re.search(r"<TempoMap\b.*?</TempoMap>", text, re.DOTALL)
    if not m:
        raise ValueError(f"No <TempoMap> in {Path(path).name}")
    root = ET.fromstring(m.group(0))

    # (bbt, order, kind, value): meters sort before tempos at the same spot, so a
    # tempo's fractional bar is computed with the meter that's active there.
    events: list[tuple[tuple[int, int, int], int, str, object]] = []
    for el in root.iter("Meter"):
        ts = TimeSig(int(el.get("divisions-per-bar", "4")), int(el.get("note-value", "4")))
        events.append((_bbt(el.get("bbt", "1|1|0")), 0, "meter", ts))
    for el in root.iter("Tempo"):
        if el.get("active", "1") == "0":
            continue
        npm = float(el.get("npm", "120"))
        note_type = int(el.get("note-type", "4"))
        # npm counts `note_type` notes per minute; the engine thinks in quarters.
        bpm = round(npm * 4 / note_type, 3)
        bbt = _bbt(el.get("bbt", "1|1|0"))
        if el.get("type", "Constant") != "Constant":
            end = float(el.get("enpm", npm)) * 4 / note_type
            warnings.append(
                f"Tempo ramp at bar {bbt[0]} ({bpm:g} -> {end:g} bpm) is treated as a steady {bpm:g} bpm."
            )
        events.append((bbt, 1, "tempo", bpm))
    if not any(k == "tempo" for _, _, k, _ in events):
        raise ValueError(f"No tempo in the <TempoMap> of {Path(path).name}")
    if root.find("MusicTimes") is not None and len(root.find("MusicTimes")) > 0:
        warnings.append("The session has BBT markers (music times); they're ignored.")

    events.sort(key=lambda e: (e[0], e[1]))
    # A meter listed before the first tempo gets the first tempo's bpm.
    bpm = next(v for _, _, k, v in events if k == "tempo")
    ts = TimeSig()
    by_bar: dict[float, TempoPoint] = {}
    for (bars, beats, ticks), _, kind, value in events:
        if kind == "meter":
            ts = value  # type: ignore[assignment]
            if (beats, ticks) != (1, 0):
                warnings.append(f"Time signature change at {bars}|{beats}|{ticks} isn't on beat 1.")
        else:
            bpm = value  # type: ignore[assignment]
        bar = bars + ((beats - 1) + ticks / BBT_TICKS_PER_BEAT) / ts.numerator
        if kind == "tempo" and bar != bars:
            warnings.append(f"Tempo change at {bars}|{beats}|{ticks} isn't on beat 1 (bar {bar:.3f}).")
        bar = round(bar, 6)
        by_bar[bar] = TempoPoint(bar, bpm, ts)  # type: ignore[arg-type]

    points = [by_bar[b] for b in sorted(by_bar)]
    if points[0].bar > 1:
        points.insert(0, TempoPoint(1.0, points[0].bpm, points[0].time_sig))
    return points

