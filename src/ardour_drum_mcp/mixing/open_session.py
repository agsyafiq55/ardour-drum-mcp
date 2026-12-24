"""Find the session that's open in Ardour, and guard writes to it.

Never save a named snapshot for this: Ardour then copies every MIDI file in the session.
"""

from __future__ import annotations

import math
import os
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from ..ardour.client import ArdourError
from ..ardour.session_file import ENV_SESSION_FILE, default_config_dirs
from . import session_xml as sx

COPY_MARK = "ai-mix-copy.txt"
COPY_TEXT = "This session folder is a copy that the AI mixing tools may change. Delete this file to stop them.\n"


def _folders_in_use(proc: Path = Path("/proc")) -> set[Path]:
    """Session folders whose files a running Ardour has open (Linux only)."""
    folders = set()
    for pid in proc.glob("[0-9]*"):
        try:
            if not os.readlink(pid / "exe").rpartition("/")[2].startswith("ardour-"):
                continue
            targets = [os.readlink(fd) for fd in (pid / "fd").iterdir()]
        except OSError:
            continue
        folders |= {Path(t.split("/interchange/")[0]) for t in targets if "/interchange/" in t}
    return {f for f in folders if any(f.glob("*.ardour"))}


def _last_opened() -> Path | None:
    for config in default_config_dirs():
        try:
            return Path((config / "recent").read_text(encoding="utf-8").splitlines()[1])
        except (OSError, IndexError):
            continue
    return None


def open_session_file() -> Path:
    """The open session's newest saved file. Copies share one session name, so the name can't tell them apart."""
    env = os.environ.get(ENV_SESSION_FILE)
    if env:
        return Path(env).expanduser()
    folders = _folders_in_use()
    if len(folders) > 1:
        names = ", ".join(sorted(f.name for f in folders))
        raise ArdourError(f"More than one session is open ({names}). Close the others, or set {ENV_SESSION_FILE}.")
    folder = folders.pop() if folders else _last_opened()
    files = sorted(folder.glob("*.ardour"), key=lambda p: p.stat().st_mtime) if folder else []
    if not files:
        raise ArdourError(f"Couldn't find the open session's folder. Set {ENV_SESSION_FILE} to its .ardour file.")
    return files[-1]


async def unsaved_faders(client: Any, session_file: Path) -> list[str]:
    """Tracks whose fader in Ardour differs from the saved file."""
    root = ET.parse(session_file).getroot()
    saved = {r.get("name"): float(c.get("value")) for r in sx.routes(root)
             if (c := r.find("Processor[@type='amp']/Controllable[@name='gaincontrol']")) is not None}
    moved = []
    for t in (await client.call("tracks_list"))["tracks"]:
        info = await client.call("track_get_info", {"id": t["id"]})
        live = (info.get("fader") or {}).get("db")
        if live is None or t["name"] not in saved:
            continue
        gain = saved[t["name"]]
        db = 20 * math.log10(gain) if gain > 0 else -200
        if abs(max(db, -100) - max(live, -100)) > 0.05:
            moved.append(t["name"])
    return moved


def is_marked_copy(folder: Path) -> bool:
    return (folder / COPY_MARK).is_file()


def mark_copy(folder: Path) -> None:
    (folder / COPY_MARK).write_text(COPY_TEXT, encoding="utf-8")
