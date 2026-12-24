"""Render a session to WAV files with Ardour's command-line export tool.

The tool exports the whole session range through Master, and nothing else. Parts are made by
exporting edited copies of the session file. All work happens in a cache folder: audio is
linked, everything Ardour might write to is copied.
"""

from __future__ import annotations

import copy
import hashlib
import os
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import soundfile as sf

from ..ardour.session_file import default_config_dirs
from . import session_xml as sx

ENV_EXPORT_TOOL = "ARDOUR_EXPORT_TOOL"
EXPORT_TOOLS = ("ardour9-export", "ardour-export")
MAX_PARALLEL = 3  # each light render needs about 1.5 GB
EXPORT_TRIES = 2
EXPORT_TIMEOUT = 1800


class RenderError(RuntimeError):
    pass


@dataclass
class Render:
    mix: Path
    stems: dict[str, Path]
    groups: dict[str, list[str]]
    start_seconds: float
    sections: list[tuple[str, float, float]]
    warnings: list[str] = field(default_factory=list)
    resting: set[str] = field(default_factory=set)  # groups without a region in the rendered part


def default_cache_dir() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ardour-drum-mcp"


def find_export_tool() -> str:
    env = os.environ.get(ENV_EXPORT_TOOL)
    found = env or next(filter(None, map(shutil.which, EXPORT_TOOLS)), None)
    if not found:
        raise RenderError(
            f"Ardour's export tool ({EXPORT_TOOLS[0]}) isn't installed or on PATH. Set {ENV_EXPORT_TOOL}, or export "
            "the song from Ardour (Session > Export) and pass the file as audio_file."
        )
    return found


def _copy_tree(src: Path, dst: Path, **kw) -> None:
    shutil.copytree(src, dst, ignore_dangling_symlinks=True, **kw)


def _private_config(folder: Path) -> None:
    """A copy of Ardour's settings for the export tool, which would otherwise add every
    render to the user's list of recent sessions."""
    folder.mkdir()
    ours = {d.name: d for d in default_config_dirs()}
    home = next(iter(ours.values())).parent
    for f in home.iterdir() if home.is_dir() else ():
        if f.name in ours:
            _copy_tree(f, folder / f.name, ignore=shutil.ignore_patterns("recent"))
        else:
            (folder / f.name).symlink_to(f)


def _export(tool: str, folder: Path, name: str, out: Path, seconds: float) -> Path:
    """Run the export tool. It sometimes crashes while closing, after the file is complete, so the
    file's length decides whether it worked, not the exit code."""
    cmd = [tool, "-b", "float", "-o", str(out), str(folder), name]
    env = {**os.environ, "XDG_CONFIG_HOME": str(folder / "config")}
    for _ in range(EXPORT_TRIES):
        out.unlink(missing_ok=True)
        try:
            done = subprocess.run(
                cmd, env=env, capture_output=True, text=True, errors="replace", timeout=EXPORT_TIMEOUT)
        except subprocess.TimeoutExpired:
            raise RenderError(f"Rendering '{name}' took over {EXPORT_TIMEOUT // 60} minutes and was stopped.") from None
        if out.is_file() and _seconds(out) >= seconds - 0.1:
            return out
    tail = " / ".join((done.stderr or done.stdout).strip().splitlines()[-3:])
    raise RenderError(f"Ardour's export tool failed on '{name}' (exit {done.returncode}). {tail}")


def _seconds(path: Path) -> float:
    try:
        return sf.info(path).duration
    except sf.LibsndfileError:
        return 0.0


def _work_copy(session_dir: Path, folder: Path) -> Path:
    """Build a session folder that shares audio with `session_dir`. Returns its audio folder."""
    audio_dirs = sorted((session_dir / "interchange").glob("*/audiofiles"))
    if not audio_dirs:
        raise RenderError(f"{session_dir} has no interchange/*/audiofiles folder.")
    for src in audio_dirs:
        dst = folder / src.relative_to(session_dir)
        dst.mkdir(parents=True)
        for f in src.iterdir():
            (dst / f.name).symlink_to(f)
        midi = src.parent / "midifiles"
        if midi.is_dir():
            _copy_tree(midi, dst.parent / "midifiles")
    if (session_dir / "plugins").is_dir():
        _copy_tree(session_dir / "plugins", folder / "plugins")
    if (session_dir / "externals").is_dir():
        (folder / "externals").symlink_to(session_dir / "externals")
    for name in ("analysis", "dead", "export", "peaks"):
        (folder / name).mkdir()
    return folder / audio_dirs[0].relative_to(session_dir)


def _write(root: ET.Element, folder: Path, name: str) -> str:
    ET.ElementTree(root).write(folder / f"{name}.ardour", encoding="UTF-8", xml_declaration=True)
    return name


def _freeze_key(root: ET.Element, name: str, folder: Path) -> str:
    """Changes when the track's notes, instrument settings, timing or length change; not when the mix does."""
    r = sx.route(root, name)
    instrument, count = sx.instrument(r)
    processors = r.findall("Processor")
    chain = [p for p in processors[: processors.index(instrument) + 1] if sx.is_plugin(p)]
    h = hashlib.sha256(repr((sx.session_range(root), count)).encode())
    pl = sx.playlist(root, r)
    used = {v for reg in pl.iter("Region") for k, v in reg.attrib.items() if k.startswith("source-")}
    for el in (pl, root.find("TempoMap"), *r.findall("Automation"), *chain):
        el = copy.deepcopy(el)
        for x in el.iter("lv2"):
            x.attrib.pop("state-dir", None)  # renumbered on every save; its content counts below
        h.update(ET.tostring(el))
    names = {s.get("name") for s in root.find("Sources") if s.get("id") in used}
    for f in sorted(folder.glob("interchange/*/midifiles/*")):
        if f.name in names:
            h.update(f.read_bytes())
    for plugin in chain:
        for state in plugin.iter("lv2"):
            for f in sorted((folder / "plugins" / plugin.get("id") / state.get("state-dir", "-")).rglob("*")):
                if f.is_file():
                    h.update(f.read_bytes())
    return h.hexdigest()[:16]


def _freeze(tool: str, root: ET.Element, name: str, folder: Path, frozen_dir: Path) -> Path:
    slug = hashlib.sha256(name.encode()).hexdigest()[:8]
    wav = frozen_dir / f"{slug}-{_freeze_key(root, name, folder)}.wav"
    if not wav.is_file():
        alone = copy.deepcopy(root)
        sx.freeze_only(alone, name)
        new = folder / wav.name
        start, end = sx.session_range(alone)
        _export(tool, folder, _write(alone, folder, f"freeze-{slug}"), new, (end - start) / sx.SUPERCLOCK)
        if _is_silent(new):
            return new  # not kept: the cause can be outside the session, like a missing drum kit
        for old in frozen_dir.glob(f"{slug}-*.wav"):
            old.unlink()
        new.rename(wav)
    return wav


def _is_silent(path: Path) -> bool:
    with sf.SoundFile(path) as f:
        return all(abs(block).max(initial=0) < 1e-5 for block in f.blocks(blocksize=1 << 18))


def render(
    session_file: Path,
    session_dir: Path,
    cache_dir: Path,
    out_dir: Path,
    span: tuple[float, float] | None = None,
    groups: dict[str, list[str]] | None = None,
) -> Render:
    """Render the mix (as exported) and one file per group (before the Master's plugins).

    `span` is (start, end) in seconds. Instruments are frozen for the whole song once and reused.
    """
    tool = find_export_tool()
    root = ET.parse(session_file).getroot()
    warnings: list[str] = []
    soloed = sx.clear_solo(root)
    if soloed:
        warnings.append(f"Solo was on for {', '.join(soloed)}; the check ignores solo.")
    try:
        song = sx.session_range(root)
        late = sx.tracks_after(root, song[1])
        if late:
            warnings.append(f"Cut off by the session's end marker: {', '.join(late)}. Exports lose that part too.")
        grouped = sx.group_tracks(root, groups)
        sx.master(root)
        start, end = song
        if span:
            start = max(song[0], round(span[0] * sx.SUPERCLOCK))
            end = min(song[1], round(span[1] * sx.SUPERCLOCK))
            if end <= start:
                raise ValueError("That part of the song is outside the session's start/end markers.")
        resting = {g for g, names in grouped.items() if not any(sx.plays(root, n, start, end) for n in names)}
        marks = sx.sections(root)
    except ValueError as exc:
        raise RenderError(str(exc)) from None

    frozen_dir = cache_dir / "frozen"
    frozen_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache_dir, prefix="session-") as tmp:
        folder = Path(tmp)
        audio_dir = _work_copy(session_dir, folder)
        _private_config(folder / "config")
        # One at a time: a sampled drum kit can need many GB of memory.
        frozen = {i.name: _freeze(tool, root, i.name, folder, frozen_dir) for i in sx.instruments(root)}
        for name, wav in frozen.items():
            if wav.parent == folder:
                warnings.append(f"'{name}' has notes but rendered silent; check its instrument plugin.")
            (audio_dir / wav.name).symlink_to(wav)
            sx.swap_in_audio(root, name, wav.name, song[0], song[1] - song[0])

        sx.set_session_range(root, start, end)
        jobs = {"mix": _write(root, folder, "mix")}
        for group, names in grouped.items():
            part = copy.deepcopy(root)
            sx.bypass_master_plugins(part)
            sx.keep_only(part, names)
            jobs[group] = _write(part, folder, f"group-{len(jobs)}")
        with ThreadPoolExecutor(min(MAX_PARALLEL, os.cpu_count() or 1)) as pool:
            files = dict(zip(jobs, pool.map(
                lambda j: _export(tool, folder, j[1], out_dir / f"{j[1]}.wav", (end - start) / sx.SUPERCLOCK),
                jobs.items())))
    return Render(files.pop("mix"), files, grouped, start / sx.SUPERCLOCK, marks, warnings, resting)
