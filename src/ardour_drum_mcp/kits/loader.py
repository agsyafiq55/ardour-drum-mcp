"""Kit maps: which MIDI note each drum lane plays on a given drum kit."""

from __future__ import annotations

import os
import re
import tomllib
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from ..models import LANES

DEFAULT_KIT = "muldjord"


@dataclass
class KitMap:
    name: str
    notes: dict[str, list[int]]  # lane code -> MIDI notes; several notes = alternate hits

    def pitch_for(self, lane: str, hit_index: int = 0) -> int | None:
        pitches = self.notes.get(lane)
        if not pitches:
            return None
        return pitches[hit_index % len(pitches)]

    def lane_for(self, pitch: int) -> str | None:
        for lane in LANES:
            if pitch in self.notes.get(lane, ()):
                return lane
        return None


def available_kits() -> list[str]:
    """Names of the kit maps shipped with the package."""
    folder = resources.files(__package__)
    return sorted(p.name[:-5] for p in folder.iterdir() if p.name.endswith(".toml"))


def load_kit(name_or_path: str | None = None) -> KitMap:
    """Load a kit by shipped name ("gm", "muldjord"), a .toml path or a DrumGizmo midimap .xml path.

    None reads the DRUM_KIT env var, falling back to "muldjord".
    """
    spec = name_or_path or os.environ.get("DRUM_KIT") or DEFAULT_KIT
    lower = spec.lower()
    if lower.endswith(".xml"):
        return kit_from_drumgizmo_midimap(Path(spec).expanduser())
    if lower.endswith(".toml"):
        path = Path(spec).expanduser()
        return _kit_from_toml(path.read_text(encoding="utf-8"), default_name=path.stem)

    resource = resources.files(__package__) / f"{spec}.toml"
    if not resource.is_file():
        raise ValueError(
            f"unknown kit {spec!r}; shipped kits: {', '.join(available_kits())} "
            "(or pass a path to a .toml kit or a DrumGizmo midimap .xml)"
        )
    return _kit_from_toml(resource.read_text(encoding="utf-8"), default_name=spec)


def _kit_from_toml(text: str, default_name: str) -> KitMap:
    data = tomllib.loads(text)
    raw_notes = data.get("notes")
    if not isinstance(raw_notes, dict):
        raise ValueError(f"kit {default_name!r}: missing [notes] table")

    notes: dict[str, list[int]] = {}
    for lane, value in raw_notes.items():
        if lane not in LANES:
            raise ValueError(f"kit {default_name!r}: unknown lane {lane!r}")
        values = value if isinstance(value, list) else [value]
        if not values or not all(isinstance(v, int) and 0 <= v <= 127 for v in values):
            raise ValueError(f"kit {default_name!r}: lane {lane} needs a list of MIDI notes 0-127")
        notes[lane] = list(values)
    return KitMap(name=str(data.get("name", default_name)), notes=notes)


_IGNORED_WORDS = ("stopped", "xtra", "rest", "rim")


def _lane_from_instrument(instr: str) -> str | None:
    """Guess a lane from a DrumGizmo instrument name. Crashes and floors return
    placeholders ("crash", "floor") because their lane depends on order."""
    name = instr.lower()
    if any(word in name for word in _IGNORED_WORDS):
        return None
    if "kdrum" in name or "kick" in name:
        return "K"
    if "snare" in name:
        return "S"
    if "hihat" in name or "hi-hat" in name or "hat" in name:
        if "closed" in name:
            return "H"
        if "open" in name:
            return "O"
        if "pedal" in name or "foot" in name:
            return "P"
        return None
    if "ride" in name:
        return "B" if "bell" in name else "R"
    if "crash" in name:
        return "crash"
    if "china" in name:
        return "X"

    # "FTom1" contains "tom1", so floor toms must be checked before rack toms.
    digit = re.search(r"(\d+)", name)
    number = int(digit.group(1)) if digit else None
    if "ftom" in name or "floor" in name:
        return {1: "F1", 2: "F2"}.get(number, "floor")
    if "tom" in name:
        return {1: "T1", 2: "T2", 3: "F1", 4: "F2"}.get(number)
    return None


def kit_from_drumgizmo_midimap(path: str | Path) -> KitMap:
    path = Path(path)
    root = ET.parse(path).getroot()

    notes: dict[str, list[int]] = {}
    kick_instruments: list[str] = []
    crash_instruments: list[str] = []
    floor_instruments: list[str] = []

    for entry in root.iter("map"):
        instr = entry.get("instr")
        note_text = entry.get("note")
        if not instr or note_text is None:
            continue
        note = int(note_text)
        lane = _lane_from_instrument(instr)
        if lane is None:
            continue

        # Crashes / unnumbered floor toms get their lane from the order in which
        # distinct instruments appear (first crash -> C, second -> C2).
        if lane == "crash":
            if instr not in crash_instruments:
                crash_instruments.append(instr)
            idx = crash_instruments.index(instr)
            if idx > 1:
                continue
            lane = ("C", "C2")[idx]
        elif lane == "floor":
            if instr not in floor_instruments:
                floor_instruments.append(instr)
            idx = floor_instruments.index(instr)
            if idx > 1:
                continue
            lane = ("F1", "F2")[idx]

        if lane == "K":
            # One note per distinct kick sample, so alternation switches feet.
            if instr in kick_instruments:
                continue
            kick_instruments.append(instr)
            notes.setdefault("K", []).append(note)
        elif lane not in notes:
            # Several notes may trigger the same drum; the first one is enough.
            notes[lane] = [note]

    if not notes:
        raise ValueError(f"{path}: no drum instruments recognised in midimap")
    return KitMap(name=path.stem, notes=notes)
