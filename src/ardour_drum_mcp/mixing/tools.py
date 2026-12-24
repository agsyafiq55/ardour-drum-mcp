"""MCP tools for checking and changing a mix."""

from __future__ import annotations

import json
import re
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import astuple
from datetime import datetime
from hashlib import sha256
from importlib import resources
from pathlib import Path
from typing import Annotated, Any, Literal

import anyio
import numpy as np
import soundfile as sf
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ..ardour.client import ArdourError
from ..ardour.session_file import parse_tempo_map
from ..ardour.timing import bar_to_quarters
from . import analyze, mixer, report
from .mixer import MixChange
from . import session_xml as sx
from .open_session import COPY_MARK, copy_id, folder_to_change, mark_copy, open_session_file, unsaved_faders
from .render import Render, RenderError, default_cache_dir, render

INSTRUCTIONS = """
Mixing (making the whole song sound balanced and finished):
1. mixing_guide("start"): read this first. It has the workflow and the rules.
2. check_mix: renders the song and measures it. This is how you "listen".
3. mixer_overview: every fader, plugin and setting.
4. apply_mix(write=False) to preview up to 3 fixes, then write=True once the user agrees.
5. check_mix again. If a change didn't help, undo_mix.
You can't hear audio, so never claim that a mix sounds good: report what was measured and ask the user to listen.
"""


def guide_topics() -> list[str]:
    folder = resources.files(__package__) / "guides"
    return sorted(f.name.removesuffix(".md") for f in folder.iterdir() if f.name.endswith(".md"))


def read_guide(topic: str) -> str:
    return (resources.files(__package__) / "guides" / f"{topic}.md").read_text(encoding="utf-8")


def add_mixing_tools(server: MCPServer, make_client: Callable[[], Any], cache_dir: Path | None = None) -> None:
    cache = cache_dir or default_cache_dir()

    # One at a time: checks and changes share the log, and a check can need most of the memory.
    lock = anyio.Lock()

    def state_dir(folder: Path) -> Path:
        state = cache / sha256(str(folder.resolve()).encode()).hexdigest()[:12]
        _match_history(state, copy_id(folder))
        return state

    @server.tool(structured_output=False)
    def mixing_guide(topic: str = "start") -> str:
        """How to mix with these tools. Read "start" before the first mix of a conversation; it lists the other
        topics (drums, guitars, bass, vocals, master-bus, ardour-plugins, general and more)."""
        if topic not in guide_topics():
            raise ToolError(f"No guide called '{topic}'. Topics: {', '.join(guide_topics())}")
        return read_guide(topic)

    @server.tool(structured_output=False)
    async def check_mix(
        start_bar: Annotated[int | None, Field(ge=1)] = None,
        bars: Annotated[int | None, Field(ge=1)] = None,
        style: Literal["general", "metal"] = "general",
        reference: str | None = None,
        audio_file: str | None = None,
        groups: dict[str, list[str]] | None = None,
        snapshot: str | None = None,
    ) -> str:
        """Render the open session, as last saved, and measure how it sounds: loudness, peaks, tone, stereo,
        which groups of tracks are buried or fight each other, and what changed since the last check.
        Doesn't change the session.

        Leave start_bar and bars empty for the whole song (minutes; the first check is slowest because drum
        plugins are rendered once and kept). A loud 8-16 bar part is much faster and good for checking one change.
        reference: path to a released song (wav, flac, mp3) to compare with; ask the user for one.
        audio_file: measure this exported file instead of rendering. No per-group results.
        groups: corrects the guessed groups, e.g. {"guitars": ["Track 4"]}.
        snapshot: which saved version to check, if the newest isn't the one the user has open."""
        if (start_bar is None) != (bars is None):
            raise ToolError("Give both start_bar and bars, or neither.")
        ref = _load(reference) if reference else None
        try:
            if audio_file:
                data = _load(audio_file)
                return await anyio.to_thread.run_sync(lambda: _file_report(data, ref, style))
            async with lock:
                async with make_client() as client:
                    file = open_session_file(snapshot)
                    moved = await unsaved_faders(client, file)
                part = f"bars-{start_bar}-{start_bar + bars - 1}" if start_bar and bars else "song"
                part += "-" + re.sub(r"[^\w-]+", "_", snapshot) if snapshot else ""
                text = await anyio.to_thread.run_sync(
                    lambda: _check(file, state_dir(file.parent), start_bar, bars, style, ref, groups, part))
            others = len(list(file.parent.glob("*.ardour"))) - 1
            if others and not snapshot:
                text += (f"\nNote: the folder has {others} other saved version{'s' if others > 1 else ''}. "
                         "If the user has an older one open, pass its name as snapshot.")
            if moved:
                text += "\nWarning: this checked the saved session, but these faders have moved since: "
                text += f"{', '.join(moved)}. Ask the user to save in Ardour, then check again."
            return text
        except (ArdourError, RenderError) as exc:
            raise ToolError(str(exc)) from None
        except OSError as exc:
            raise ToolError(f"Couldn't prepare or read the render: {exc}") from None

    @server.tool(structured_output=False)
    async def mixer_overview(track: str | None = None) -> str:
        """Every track and bus with its fader, pan, sends, plugins and settings.
        With track: only that one, with the allowed range of every setting."""
        try:
            async with make_client() as client:
                return await mixer.overview(client, track)
        except ArdourError as exc:
            raise ToolError(str(exc)) from None

    @server.tool(structured_output=False)
    async def apply_mix(changes: list[MixChange], write: bool = False) -> str:
        """Change faders, pans, mutes, sends and plugins. Previews old -> new values; write=True does it.

        Each change names a track, why, and what to set. Plugin settings use their label and own unit, e.g.
        {"track": "Vocals", "why": "harsh", "plugin": "ACE EQ", "params": {"Gain 3": -3}}.
        Preview first and get the user's OK. If anything fails, the whole batch is put back.
        Only writes to a session folder marked as a copy (see mark_mix_copy), and saves the session after."""
        if not changes:
            raise ToolError("Give at least one change.")
        try:
            if not write:
                async with make_client() as client:
                    lines = await mixer.preview(client, changes)
                return "\n".join(["Preview, nothing changed yet:", *lines])
            async with lock, make_client() as client:
                lines = await mixer.apply(client, changes, state_dir(_need_copy()) / "changes.jsonl")
                await _save(client, lines)
            lines.append("Run check_mix on the same part to see if it helped.")
            return "\n".join(["Changed, read back and saved:", *lines])
        except ArdourError as exc:
            raise ToolError(str(exc)) from None

    @server.tool(structured_output=False)
    async def undo_mix() -> str:
        """Put back everything the last apply_mix(write=True) changed. Call again to go further back.
        Settings that the user has changed by hand since then are left alone and listed."""
        try:
            async with lock, make_client() as client:
                lines = await mixer.undo_last(client, state_dir(_need_copy()) / "changes.jsonl")
                await _save(client, lines)
            return "\n".join(["Undone and saved:", *lines])
        except ArdourError as exc:
            raise ToolError(str(exc)) from None

    @server.tool(structured_output=False)
    async def mark_mix_copy(folder_name: str) -> str:
        """Allow apply_mix to change the open session. Only call this after the user has said that the open
        session is a copy. folder_name is its folder's name, as the user gave it."""
        try:
            folder = folder_to_change()
        except ArdourError as exc:
            raise ToolError(str(exc)) from None
        if folder.name != folder_name:
            raise ToolError(f"The open session is in '{folder.name}', not '{folder_name}'. Ask the user which is right.")
        mark_copy(folder)
        return f"'{folder.name}' is marked as a copy ({COPY_MARK}). Mix changes are allowed there."


def _match_history(state: Path, mark: str | None) -> None:
    """Drop the change log and the "before" mixes if they belong to an earlier copy with the same name."""
    owner = state / "copy-id"
    if owner.is_file() and owner.read_text(encoding="utf-8") != mark:
        for old in (*state.glob("before-*.wav"), *state.glob("listen-*.wav"), *state.glob("last-*.json"),
                    state / "changes.jsonl", owner):
            old.unlink(missing_ok=True)
    if mark is not None:
        state.mkdir(parents=True, exist_ok=True)
        owner.write_text(mark, encoding="utf-8")


async def _save(client: Any, lines: list[str]) -> None:
    try:
        await client.call("session_save")
    except ArdourError as exc:
        raise ArdourError("\n".join(["These changes were made in Ardour but not saved. Ask the user to save there.",
                                     *lines, str(exc)])) from None


def _need_copy() -> Path:
    folder = folder_to_change()
    if copy_id(folder) is None:
        raise ToolError(
            f"'{folder.name}' isn't marked as a copy, so it won't be changed. Ask the user whether it's a copy. If not, "
            "they can close Ardour, duplicate the session folder and open the duplicate. Then call mark_mix_copy."
        )
    return folder


def _load(path: str) -> tuple[np.ndarray, int]:
    try:
        return analyze.load(Path(path).expanduser())
    except (sf.LibsndfileError, OSError) as exc:
        raise ToolError(f"Can't read {path}: {exc}") from None


def _file_report(data: tuple[np.ndarray, int], ref: tuple[np.ndarray, int] | None, style: str) -> str:
    mix = analyze.measure(*data)
    if mix is None:
        raise RenderError("That file is silent.")
    against = analyze.measure(*ref) if ref else None
    lines = report.mix_lines(mix)
    if against:
        lines += report.mix_lines(against, "Reference")
    problems = report.find_problems(mix, {}, {}, [], style, against)
    return "\n".join(lines + report.problem_lines(problems))


def _span(session_file: Path, start_bar: int, bars: int, warnings: list[str]) -> tuple[float, float]:
    root = ET.parse(session_file).getroot()
    tempo_map = root.find("TempoMap")
    if any(t.get("type", "Constant") != "Constant" for t in tempo_map.iter("Tempo")):
        warnings.append("The tempo changes gradually somewhere, so bar positions inside that change are approximate.")
    if tempo_map.find("MusicTimes/*") is not None:
        warnings.append("Some markers restart the bar count. They're ignored, so bar numbers can be off.")
    tempo = parse_tempo_map(session_file)
    ticks = [round(bar_to_quarters(bar, tempo) * sx.TICKS) for bar in (start_bar, start_bar + bars)]
    first, last = (sx.superclocks(root, f"b{t}") / sx.SUPERCLOCK for t in ticks)
    return first, last


def _check(session_file: Path, state: Path, start_bar: int | None, bars: int | None, style: str,
           ref: tuple[np.ndarray, int] | None, groups: dict[str, list[str]] | None, part: str) -> str:
    warnings: list[str] = []
    try:
        span = _span(session_file, start_bar, bars, warnings) if start_bar and bars else None
    except ValueError as exc:
        raise RenderError(str(exc)) from None
    state.mkdir(parents=True, exist_ok=True)
    saved = datetime.fromtimestamp(session_file.stat().st_mtime)
    with tempfile.TemporaryDirectory(dir=state, prefix="render-") as out:
        done = render(session_file, session_file.parent, state, Path(out), span, groups)
        mix_audio, rate = analyze.load(done.mix)
        audio = {name: analyze.load(path) for name, path in done.stems.items()}
    mix = analyze.measure(mix_audio, rate)
    if mix is None:
        raise RenderError("The render is silent, so there's nothing to measure. Are all tracks muted?")
    measured = {name: analyze.measure(*a) for name, a in audio.items()}
    stands_out, clashes = analyze.compare_groups({n: a for n, a in audio.items() if measured[n]})
    against = analyze.measure(*ref) if ref else None
    playing = {name: m for name, m in measured.items() if m or name not in done.resting}
    problems = report.find_problems(mix, playing, stands_out, clashes, style, against)

    length = report.clock(len(mix_audio) / rate)
    what = f"bars {start_bar}-{start_bar + bars - 1}" if start_bar and bars else "song"
    lines = [f"Checked {what} ({length} long) in '{session_file.name}', saved {saved:%Y-%m-%d %H:%M}"]
    lines += report.mix_lines(mix)
    if against:
        lines += report.mix_lines(against, "Reference")
    lines += report.group_lines(measured, done.groups, stands_out, done.resting)
    if span is None and len(done.sections) > 1:
        lines += _section_lines(done, mix_audio, audio, rate)
    lines += report.problem_lines(problems)

    summary = {
        "mix": mix.as_dict(), "groups": {n: m.lufs if m else None for n, m in measured.items()},
        "stands_out": stands_out, "clashes": [astuple(c) for c in clashes], "problems": len(problems)}
    last = state / f"last-{part}.json"
    before = state / f"before-{part}.wav"
    if last.is_file():
        old = json.loads(last.read_text(encoding="utf-8"))
        lines += report.change_lines(old, summary)
    last.write_text(json.dumps(summary), encoding="utf-8")
    changes = state / "changes.jsonl"
    if not (changes.is_file() and changes.read_text(encoding="utf-8")):
        sf.write(before, mix_audio, rate, subtype="FLOAT")
    elif before.is_file():
        lines += _listening_files(state, part, mix_audio, mix.lufs, before)
    lines += [f"Warning: {w}" for w in warnings + done.warnings]
    return "\n".join(lines)


def _section_lines(done: Render, mix: np.ndarray, audio: dict[str, tuple[np.ndarray, int]], rate: int) -> list[str]:
    lines = ["Sections (LUFS):"]
    for name, start, end in done.sections:
        a, b = (min(max(int((t - done.start_seconds) * rate), 0), len(mix)) for t in (start, end))
        if a >= b:
            continue
        levels = {n: analyze.loudness(d[a:b], rate) for n, (d, _) in audio.items()}
        playing = ", ".join(f"{n} {v:.0f}" for n, v in levels.items() if v > analyze.SILENCE_LUFS)
        lines.append(f"  {report.clock(start)} {name}: mix {analyze.loudness(mix[a:b], rate):.1f} ({playing})")
    return lines


def _listening_files(state: Path, part: str, now: np.ndarray, now_lufs: float, before: Path) -> list[str]:
    """The mix without any AI changes and the current one, at the same loudness: louder always seems better."""
    old, rate = analyze.load(before)
    old_lufs = analyze.loudness(old, rate)
    level = min(now_lufs, old_lufs)
    paths = []
    for name, data, lufs in (("before", old, old_lufs), ("after", now, now_lufs)):
        path = state / f"listen-{part}-{name}.wav"
        sf.write(path, data * 10 ** ((level - lufs) / 20), rate, subtype="PCM_24")
        paths.append(f"  {name}: {path}")
    return ["For the user to compare by ear (before = without your changes, both at the same loudness):", *paths]
