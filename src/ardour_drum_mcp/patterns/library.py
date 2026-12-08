"""Loads drum patterns (built-in + user folders) and lets tools search them."""

from __future__ import annotations

import dataclasses
import difflib
import logging
import os
import random
import re
from pathlib import Path

from ..engine.grid import parse_grid
from ..models import Grid, TimeSig

log = logging.getLogger(__name__)

BUILTIN_DIR = Path(__file__).parent / "builtin"
MIDI_SUFFIXES = {".mid", ".midi"}


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "pattern"


def parse_time_sig(time_sig: TimeSig | str | None) -> TimeSig | None:
    """Accept a TimeSig, a string like "3/4", or None (no filter)."""
    if time_sig is None or isinstance(time_sig, TimeSig):
        return time_sig
    num, sep, den = str(time_sig).strip().partition("/")
    try:
        if not sep:
            raise ValueError
        return TimeSig(int(num), int(den))
    except ValueError:
        raise ValueError(f"Bad time signature {time_sig!r}, expected something like '3/4'") from None


def ts_str(time_sig: TimeSig) -> str:
    return f"{time_sig.numerator}/{time_sig.denominator}"


def _default_user_dirs() -> list[Path]:
    dirs = [
        Path(p).expanduser()
        for p in os.environ.get("PATTERN_DIRS", "").split(os.pathsep)
        if p.strip()
    ]
    repo_user = Path.cwd() / "patterns" / "user"
    if repo_user.is_dir():
        dirs.append(repo_user)
    return dirs


class PatternLibrary:
    def __init__(self, dirs: list[Path] | None = None) -> None:
        self.errors: list[str] = []
        self._grids: dict[str, Grid] = {}
        self._loaded_dirs: set[Path] = set()

        self._load_dir(BUILTIN_DIR, source="builtin")
        for d in _default_user_dirs() if dirs is None else dirs:
            d = Path(d).expanduser()
            if not d.is_dir():
                self._error(f"{d}: pattern folder not found")
                continue
            self._load_dir(d, source=str(d))

    # ---- loading ----

    def _error(self, message: str) -> None:
        log.warning(message)
        self.errors.append(message)

    def _load_dir(self, root: Path, source: str) -> None:
        key = root.resolve()
        if key in self._loaded_dirs:  # same folder listed twice (env var + patterns/user)
            return
        self._loaded_dirs.add(key)

        for path in sorted(root.rglob("*")):
            suffix = path.suffix.lower()
            if not path.is_file() or (suffix != ".txt" and suffix not in MIDI_SUFFIXES):
                continue
            # Skip notes like patterns/builtin/README.txt that aren't grids.
            if path.stem.lower() == "readme":
                continue
            try:
                if suffix == ".txt":
                    grid = parse_grid(path.read_text(encoding="utf-8"), source=source)
                else:
                    grid = self._load_midi(path, source)
                    if grid is None:
                        continue
            except Exception as exc:  # a bad user file must never take the server down
                self._error(f"{path}: {exc}")
                continue
            self._add(grid, path)

    def _load_midi(self, path: Path, source: str) -> Grid | None:
        try:
            from ..engine.midi_import import midi_to_grid
        except ImportError:
            self._error(f"{path}: skipped, MIDI import is not available yet")
            return None
        grid = midi_to_grid(path, id=_slug(path.stem))
        grid.source = source
        return grid

    def _add(self, grid: Grid, path: Path) -> None:
        if grid.id in self._grids:
            base = f"{_slug(path.parent.name)}_{grid.id}"
            new_id, n = base, 2
            while new_id in self._grids:
                new_id, n = f"{base}_{n}", n + 1
            log.info("%s: id %r already taken, renamed to %r", path, grid.id, new_id)
            grid = dataclasses.replace(grid, id=new_id)
        self._grids[grid.id] = grid

    # ---- queries ----

    def __len__(self) -> int:
        return len(self._grids)

    def __contains__(self, pattern_id: object) -> bool:
        return pattern_id in self._grids

    def list(
        self,
        style: str | None = None,
        bpm: float | None = None,
        kind: str | None = None,
        time_sig: TimeSig | str | None = None,
    ) -> list[Grid]:
        ts = parse_time_sig(time_sig)
        out = [
            g
            for g in self._grids.values()
            if (style is None or g.style == style)
            and (kind is None or g.kind == kind)
            and (ts is None or g.time_sig == ts)
            and (bpm is None or _bpm_distance(g, bpm) == 0)
        ]
        return sorted(out, key=lambda g: (g.kind, g.style, g.id))

    def get(self, pattern_id: str) -> Grid:
        try:
            return self._grids[pattern_id]
        except KeyError:
            close = difflib.get_close_matches(pattern_id, self._grids, n=5, cutoff=0.4)
            hint = f" Did you mean: {', '.join(close)}?" if close else ""
            raise KeyError(f"No pattern with id {pattern_id!r}.{hint}") from None

    def styles(self, time_sig: TimeSig | str | None = None) -> list[str]:
        return sorted({g.style for g in self.list(time_sig=time_sig)})

    def meters(self) -> list[str]:
        sigs = {g.time_sig for g in self._grids.values()}
        return [ts_str(t) for t in sorted(sigs, key=lambda t: (t.denominator, t.numerator))]

    def pick(
        self,
        style: str,
        bpm: float | None = None,
        kind: str | None = "groove",
        rng: random.Random | None = None,
        time_sig: TimeSig | str | None = None,
    ) -> Grid:
        """Best pattern for a style: in-range bpm first, then the closest range.

        With `time_sig`, only patterns in that meter count.
        Ties are broken by `rng` if given, otherwise by id, so results are repeatable.
        """
        ts = parse_time_sig(time_sig)
        if style not in self.styles():
            raise KeyError(
                f"No patterns with style {style!r}. Available styles: {', '.join(self.styles())}"
            )
        candidates = self.list(style=style, kind=kind, time_sig=ts)
        if not candidates:
            if ts is None:
                raise KeyError(f"Style {style!r} has no patterns of kind {kind!r}")
            in_meter = sorted({g.style for g in self.list(kind=kind, time_sig=ts)})
            where = f"{kind} patterns" if kind else "patterns"
            if in_meter:
                hint = f"Styles with {where} in {ts_str(ts)}: {', '.join(in_meter)}"
            else:
                hint = f"No {where} in {ts_str(ts)} at all. Meters available: {', '.join(self.meters())}"
            raise KeyError(f"Style {style!r} has no {where} in {ts_str(ts)}. {hint}")
        if bpm is None:
            best = candidates
        else:
            # Patterns with no bpm range fit any tempo, but rank just after a real in-range match.
            def rank(g: Grid) -> tuple[float, int]:
                return (_bpm_distance(g, bpm), g.bpm_min is None)

            top = min(rank(g) for g in candidates)
            best = [g for g in candidates if rank(g) == top]
        return rng.choice(best) if rng else best[0]

    @staticmethod
    def summary_line(grid: Grid) -> str:
        if grid.bpm_min is None:
            bpm = "any bpm"
        elif grid.bpm_min == grid.bpm_max:
            bpm = f"{grid.bpm_min}bpm"
        else:
            bpm = f"{grid.bpm_min}-{grid.bpm_max}bpm"
        bars = f"{grid.bars} bar" + ("s" if grid.bars != 1 else "")
        parts = [grid.id, grid.style, bpm, bars]
        if grid.time_sig != TimeSig():
            parts.append(ts_str(grid.time_sig))
        line = "  ".join(parts)
        return f"{line}  - {grid.description}" if grid.description else line


def _bpm_distance(grid: Grid, bpm: float) -> float:
    """0 if bpm is inside the pattern's range (or it has none), else how far outside it is."""
    if grid.bpm_min is None:
        return 0
    hi = grid.bpm_max if grid.bpm_max is not None else grid.bpm_min
    if bpm < grid.bpm_min:
        return grid.bpm_min - bpm
    if bpm > hi:
        return bpm - hi
    return 0
