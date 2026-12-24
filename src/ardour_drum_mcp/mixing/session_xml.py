"""Edits to a private copy of an .ardour file, so parts of a song can be rendered on their own.

Nothing here touches the user's session: every function works on a parsed tree.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass

import numpy as np

from ..ardour.timing import BBT_TICKS_PER_BEAT as TICKS  # per quarter note

SUPERCLOCK = 282_240_000  # Ardour's time unit: ticks per second
PLUGIN_TYPES = {"lv2", "luaproc", "lxvst", "vst3", "windows-vst", "mac-vst", "audiounit", "ladspa"}
MUTE_EVERYWHERE = "PreFader,PostFader,Listen,Main,SurroundSend"

# Checked in this order: "Bass Drum" is a drum, "Bass Guitar" is a bass.
GROUP_WORDS = {
    "drums": r"drums?|drumgizmo|kick|kd|kdrum\w*|snare\w*|toms?\d*|ftoms?\d*|hi-?hats?|hats?|hh|oh|oh[lrc]\w*|"
    r"overheads?|cymbals?|ride|crash|china|splash|amb\w*|rooms?|perc\w*",
    "bass": r"bass\w*|sub",
    "vocals": r"vocals?|vox|voice|scream\w*|growl\w*|choir|sing\w*|harmon(?:y|ies)",
    "guitars": r"guitars?|gtrs?|rhythm|lead|riff|solo|acoustic",
    "keys": r"keys?|keyboards?|synth\w*|piano|pads?|organ|strings?|orchestra",
}


@dataclass
class Instrument:
    """A MIDI track whose sound comes from a plugin."""

    name: str
    outputs: int


def routes(root: ET.Element) -> list[ET.Element]:
    return list(root.find("Routes"))


def route(root: ET.Element, name: str) -> ET.Element:
    return next(r for r in routes(root) if r.get("name") == name)


def flags(r: ET.Element) -> set[str]:
    return set(r.find("PresentationInfo").get("flags", "").split(","))


def master(root: ET.Element) -> ET.Element:
    found = next((r for r in routes(root) if "MasterOut" in flags(r)), None)
    if found is None:
        raise ValueError("The session has no Master bus, so there is no mix to render.")
    return found


def is_track(r: ET.Element) -> bool:
    return bool(flags(r) & {"AudioTrack", "MidiTrack"})


def io(r: ET.Element, direction: str) -> ET.Element:
    return next(i for i in r.findall("IO") if i.get("direction") == direction)


def is_plugin(p: ET.Element) -> bool:
    return p.get("type") in PLUGIN_TYPES


def control(r: ET.Element, name: str) -> ET.Element | None:
    return next((c for c in r.findall("Controllable") if c.get("name") == name), None)


def is_muted(r: ET.Element) -> bool:
    mute = control(r, "mute")
    return r.get("active") == "0" or (mute is not None and float(mute.get("value", 0)) > 0)


def _tempo_points(root: ET.Element) -> tuple[list[int], list[int]]:
    """The tempo map as matching positions in ticks and in superclocks."""
    ticks, clocks, per_tick = [], [], 0.0
    for t in root.iterfind("TempoMap/Tempos/Tempo"):
        if t.get("active") == "0":
            continue
        beats, rest = t.get("quarters").split(":")
        ticks.append(int(beats) * TICKS + int(rest))
        clocks.append(int(t.get("sclock")))
        per_tick = 60 * SUPERCLOCK * int(t.get("note-type", 4)) / 4 / float(t.get("npm")) / TICKS
    if not ticks:
        raise ValueError("The session has positions in beats but no tempo map, so it can't be rendered.")
    far = 10**9
    return [*ticks, ticks[-1] + far], [*clocks, clocks[-1] + round(far * per_tick)]


def superclocks(root: ET.Element, time: str) -> int:
    """A position from the session file: "a<superclocks>" or "b<ticks>". Approximate inside a tempo ramp."""
    if time[0] == "a":
        return int(time[1:])
    ticks, clocks = _tempo_points(root)
    return round(float(np.interp(int(time[1:]), ticks, clocks)))


def region_span(root: ET.Element, region: ET.Element) -> tuple[int, int]:
    """Start and end in superclocks. Length and position can each be in either unit."""
    length, position = region.get("length").split("@")
    start = superclocks(root, position)
    if length[0] == "a":
        return start, start + int(length[1:])
    ticks, clocks = _tempo_points(root)
    end = np.interp(start, clocks, ticks) + int(length[1:])
    return start, round(float(np.interp(end, ticks, clocks)))


def plays(root: ET.Element, name: str, start: int, end: int) -> bool:
    """Does this track have a region between two superclock positions?"""
    r = route(root, name)
    return not is_muted(r) and has_regions(root, r) and any(
        a < end and b > start for a, b in
        (region_span(root, reg) for reg in playlist(root, r).findall("Region") if reg.get("muted") != "1"))


def session_range(root: ET.Element) -> tuple[int, int]:
    """Start and end of the session range, in superclocks."""
    loc = _range_location(root)
    return superclocks(root, loc.get("start")), superclocks(root, loc.get("end"))


def set_session_range(root: ET.Element, start: int, end: int) -> None:
    loc = _range_location(root)
    loc.set("start", f"a{start}")
    loc.set("end", f"a{end}")


def _range_location(root: ET.Element) -> ET.Element:
    for loc in root.iter("Location"):
        if "IsSessionRange" in loc.get("flags", ""):
            return loc
    raise ValueError("The session has no start/end markers, so it can't be rendered.")


def sections(root: ET.Element) -> list[tuple[str, float, float]]:
    """Named markers as (name, start, end) in seconds; each runs to the next one."""
    marks = sorted(
        (superclocks(root, loc.get("start")), loc.get("name")) for loc in root.iter("Location")
        if "IsMark" in loc.get("flags", "") and "IsHidden" not in loc.get("flags", ""))
    ends = [m[0] for m in marks[1:]] + [session_range(root)[1]]
    return [(name, a / SUPERCLOCK, b / SUPERCLOCK) for (a, name), b in zip(marks, ends) if b > a]


def tracks_after(root: ET.Element, end: int, slack: int = SUPERCLOCK // 2) -> list[str]:
    """Audio tracks with sound past `end`. MIDI regions often have an empty tail, so they don't count."""
    return [r.get("name") for r in routes(root)
            if is_track(r) and r.get("default-type") != "midi" and plays(root, r.get("name"), end + slack, 2**62)]


def playlist(root: ET.Element, r: ET.Element) -> ET.Element | None:
    ids = {r.get("audio-playlist"), r.get("midi-playlist")} - {None}
    return next((p for p in root.find("Playlists") if p.get("id") in ids), None)


def has_regions(root: ET.Element, r: ET.Element) -> bool:
    p = playlist(root, r)
    return p is not None and any(reg.get("muted") != "1" for reg in p.findall("Region"))


def instrument(r: ET.Element) -> tuple[ET.Element, int] | None:
    """The first plugin on a MIDI track that outputs audio, and how many channels it has."""
    if r.get("default-type") != "midi":
        return None
    for p in r.findall("Processor"):
        if is_plugin(p) and p.get("active") != "0":
            out = p.find("ConfiguredOutput")
            count = sum(int(c.get("count")) for c in (out if out is not None else []) if c.get("type") == "audio")
            if count:
                return p, count
    return None


def instruments(root: ET.Element) -> list[Instrument]:
    found = []
    for r in routes(root):
        inst = instrument(r) if is_track(r) and not is_muted(r) and has_regions(root, r) else None
        if inst:
            found.append(Instrument(r.get("name"), inst[1]))
    return found


# ---- groups ----


def guess_group(name: str) -> str | None:
    split = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Za-z])(?=\d)", " ", name)  # OHLeft, Guitar1
    words = re.sub(r"[_\W]+", " ", split).lower()
    joined = name.lower()
    for group, pattern in GROUP_WORDS.items():
        if re.search(rf"\b(?:{pattern})\b", words) or re.fullmatch(pattern, joined):
            return group
    return None


def group_tracks(root: ET.Element, override: dict[str, list[str]] | None = None) -> dict[str, list[str]]:
    """Group name -> track names. Tracks wired into each other (a drum plugin and its outputs) stay
    together: rendered apart, both would be silent."""
    chosen = {t: g for g, names in (override or {}).items() for t in names}
    tracks = [r for r in routes(root) if is_track(r)]
    known = [r.get("name") for r in tracks]
    unknown = set(chosen) - set(known)
    if unknown:
        raise ValueError(f"No track called {', '.join(sorted(unknown))}. Tracks: {', '.join(known)}")

    wired = {name: {name} for name in known}
    for r in tracks:
        for c in io(r, "Input").iter("Connection"):
            source = (c.get("other") or "").split("/")[0]
            if source in wired and wired[source] is not wired[r.get("name")]:
                merged = wired[source] | wired[r.get("name")]
                wired.update(dict.fromkeys(merged, merged))

    result: dict[str, list[str]] = {}
    for r in tracks:
        name = r.get("name")
        together = [n for n in known if n in wired[name]]
        guesses = [g for g in map(guess_group, together) if g]
        group = next((chosen[n] for n in [name, *together] if n in chosen), None)
        group = group or (max(guesses, key=guesses.count) if guesses else "other")
        if len(together) > 1 or (has_regions(root, r) and not is_muted(r)):
            result.setdefault(group, []).append(name)
    return result


# ---- edits ----


def clear_solo(root: ET.Element) -> list[str]:
    """Turn every solo off; returns the names that were soloed."""
    soloed = []
    for r in routes(root):
        solo = control(r, "solo")
        if solo is None:
            continue
        if solo.get("self-solo") == "1":
            soloed.append(r.get("name"))
        for key in ("value", "self-solo", "soloed-by-upstream", "soloed-by-downstream"):
            solo.set(key, "0")
    return soloed


def bypass_master_plugins(root: ET.Element) -> None:
    for p in master(root).findall("Processor"):
        if is_plugin(p):
            p.set("active", "0")


def keep_only(root: ET.Element, names: list[str]) -> None:
    """Mute every track that isn't in `names`, and drop its plugins to save time.
    Buses stay on, so shared effects are still heard."""
    for r in routes(root):
        if not is_track(r) or r.get("name") in names:
            continue
        mute = control(r, "mute")
        if mute is not None:
            mute.set("value", "1")
        mm = r.find("MuteMaster")
        mm.set("muted", "1")
        mm.set("mute-point", MUTE_EVERYWHERE)
        for p in r.findall("Processor"):
            if is_plugin(p):
                r.remove(p)


def _set_ports(r: ET.Element, direction: str, count: int) -> list[ET.Element]:
    side = io(r, direction)
    side.set("default-type", "audio")
    for p in list(side):
        side.remove(p)
    tag = "in" if direction == "Input" else "out"
    name = r.get("name")
    return [
        ET.SubElement(side, "Port", name=f"{name}/audio_{tag} {k + 1}", type="audio", direction=direction)
        for k in range(count)
    ]


def _straight_through(r: ET.Element) -> None:
    """Fader and trim at 0 dB, no panning."""
    for p in r.findall("Processor"):
        if p.get("type") in ("amp", "trim"):
            for c in p.findall("Controllable"):
                c.set("value", "1")
            for a in p.findall("Automation"):
                p.remove(a)
        for shell in p.findall("PannerShell"):
            shell.set("bypassed", "1")


def freeze_only(root: ET.Element, name: str) -> int:
    """Reduce the session to one instrument wired straight to Master. Returns its channel count.

    The export tool loses MIDI in sessions with more than about ten tracks (Ardour 9.8),
    so each instrument is rendered alone.
    """
    r, m = route(root, name), master(root)
    plugin, count = instrument(r)
    parent = root.find("Routes")
    for other in routes(root):
        if other is not r and other is not m:
            parent.remove(other)
    for p in m.findall("Processor"):
        if is_plugin(p):
            m.remove(p)
    seen = False
    for p in r.findall("Processor"):
        if seen and (is_plugin(p) or p.get("type") in ("intsend", "send", "insert")):
            r.remove(p)
        seen = seen or p is plugin
    for x in (r, m):
        _straight_through(x)
    outs, ins = _set_ports(r, "Output", count), _set_ports(m, "Input", count)
    _set_ports(m, "Output", count)
    for a, b in zip(outs, ins):
        ET.SubElement(a, "Connection", other=b.get("name"))
        ET.SubElement(b, "Connection", other=a.get("name"))
    return count


def swap_in_audio(root: ET.Element, name: str, wav_name: str, start: int, length: int) -> None:
    """Turn a MIDI instrument track into an audio track playing `wav_name` (its frozen sound)."""
    r = route(root, name)
    plugin, count = instrument(r)
    next_id = int(root.get("id-counter")) + 1
    ids = [str(next_id + k) for k in range(count + 2)]
    root.set("id-counter", str(next_id + count + 2))
    playlist_id, region_id, source_ids = ids[0], ids[1], ids[2:]

    for k, sid in enumerate(source_ids):
        ET.SubElement(root.find("Sources"), "Source", {
            "name": wav_name, "take-id": "", "type": "audio", "flags": "", "id": sid,
            "natural-position": "a0", "channel": str(k), "origin": "", "gain": "1"})
    pl = ET.SubElement(root.find("Playlists"), "Playlist", {
        "id": playlist_id, "name": f"{name} frozen", "type": "audio", "orig-track-id": r.get("id"),
        "shared-with-ids": "", "frozen": "0", "combine-ops": "0"})
    region = {
        "name": f"{name} frozen", "muted": "0", "opaque": "1", "locked": "0", "automatic": "0",
        "whole-file": "0", "hidden": "0", "start": "a0", "length": f"a{length}@a{start}",
        "sync-position": "a0", "ancestral-start": "a0", "ancestral-length": "a0@a0", "stretch": "1",
        "shift": "1", "layering-index": "0", "envelope-active": "0", "fade-in-active": "0",
        "fade-out-active": "0", "scale-amplitude": "1", "id": region_id, "type": "audio",
        "first-edit": "nothing", "channels": str(count)}
    for k, sid in enumerate(source_ids):
        region[f"source-{k}"] = region[f"master-source-{k}"] = sid
    ET.SubElement(pl, "Region", region)

    for key in [k for k in r.attrib if "midi" in k or "channel-m" in k] + [
        "note-mode", "step-editing", "input-active", "restore-pgm", "chase-notes"]:
        r.attrib.pop(key, None)
    r.set("default-type", "audio")
    r.set("audio-playlist", playlist_id)
    r.set("mode", "Normal")
    info = r.find("PresentationInfo")
    info.set("flags", info.get("flags").replace("MidiTrack", "AudioTrack"))
    monitor = control(r, "monitor")
    if monitor is not None:
        monitor.set("value", "2")
        monitor.set("monitoring", "MonitorDisk")
    _set_ports(r, "Input", count)
    processors = r.findall("Processor")
    before = processors[: processors.index(plugin) + 1]
    for p in processors:
        if p.get("type") == "triggerbox" or (p in before and is_plugin(p)):
            r.remove(p)
