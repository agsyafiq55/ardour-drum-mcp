"""Find the session that's open in Ardour, and guard writes to it.

Never save a named snapshot for this: Ardour then copies every MIDI file in the session.
"""

from __future__ import annotations

import math
import os
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from ..ardour.client import ArdourError
from ..ardour.session_file import ENV_SESSION_FILE, default_config_dirs
from . import session_xml as sx

COPY_MARK = "ai-mix-copy.txt"
COPY_TEXT = (
    "This session folder is a copy that the AI mixing tools may change. Delete this file to stop them.\n"
    "undo_mix can't go back past that point.\n"
)


def _folders_in_use(proc: Path = Path("/proc")) -> set[Path]:
    """Session folders whose files a running Ardour has open (Linux only)."""
    folders = set()
    for pid in proc.glob("[0-9]*"):
        try:
            if not os.readlink(pid / "exe").rpartition("/")[2].startswith("ardour-"):
                continue
            files = list((pid / "fd").iterdir())
        except OSError:
            continue
        for fd in files:
            try:
                target = os.readlink(fd)
            except OSError:
                continue  # closed in the meantime
            if "/interchange/" in target:
                folders.add(Path(target.split("/interchange/")[0]))
    return {f for f in folders if any(f.glob("*.ardour"))}


def _last_opened() -> Path | None:
    for config in default_config_dirs():
        try:
            return Path((config / "recent").read_text(encoding="utf-8").splitlines()[1])
        except (OSError, IndexError):
            continue
    return None


def open_session_file(snapshot: str | None = None) -> Path:
    """The open session's newest saved file, or the one called `snapshot`."""
    env = os.environ.get(ENV_SESSION_FILE)
    if env and not snapshot:
        return Path(env).expanduser()
    folder = Path(env).expanduser().parent if env else _open_folder()
    files = sorted(folder.glob("*.ardour"), key=lambda p: p.stat().st_mtime)
    if not snapshot:
        return files[-1]
    for f in files:
        if snapshot in (f.name, f.stem):
            return f
    raise ArdourError(f"No saved version called '{snapshot}'. There are: {', '.join(sorted(f.stem for f in files))}")


def _open_folder() -> Path:
    """Copies share one session name, so the name can't tell which folder is open."""
    folders = _folders_in_use()
    if len(folders) > 1:
        names = ", ".join(sorted(f.name for f in folders))
        raise ArdourError(f"More than one session is open ({names}). Close the others, or set {ENV_SESSION_FILE}.")
    folder = folders.pop() if folders else _last_opened()
    if not folder or not any(folder.glob("*.ardour")):
        raise ArdourError(f"Couldn't find the open session's folder. Set {ENV_SESSION_FILE} to its .ardour file.")
    return folder


def folder_to_change() -> Path:
    """The folder of the session that a change would land in: what Ardour has open, not what a setting says."""
    folder = _open_folder()
    env = os.environ.get(ENV_SESSION_FILE)
    if env and Path(env).expanduser().parent.resolve() != folder.resolve():
        raise ArdourError(f"{ENV_SESSION_FILE} points to '{Path(env).parent.name}', but Ardour has "
                          f"'{folder.name}' open. Nothing was changed. Correct or remove that setting.")
    return folder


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


def copy_id(folder: Path) -> str | None:
    """Tells this copy from an earlier one with the same name. None if the folder isn't marked as a copy."""
    mark = folder / COPY_MARK
    if not mark.is_file():
        return None
    return mark.read_text(encoding="utf-8").rpartition("id: ")[2].strip()


def mark_copy(folder: Path) -> None:
    if copy_id(folder) is None:
        (folder / COPY_MARK).write_text(f"{COPY_TEXT}id: {uuid.uuid4().hex}\n", encoding="utf-8")
