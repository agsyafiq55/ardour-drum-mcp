"""Client for Ardour's built-in MCP server (Preferences > Control Surfaces > MCP HTTP Server)."""

from __future__ import annotations

import json
import math
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from mcp import Client
from mcp.shared.exceptions import MCPError

from ardour_drum_mcp.ardour.session_file import find_session_file, parse_tempo_map
from ardour_drum_mcp.ardour.timing import (
    IMPORT_TICKS_PER_QUARTER,
    bar_to_quarters,
    bar_to_seconds,
    bbt_to_bar,
    infer_meter,
    notes_to_ardour_events,
    quarters_to_bar,
    time_sig_at,
)
from ardour_drum_mcp.models import Marker, Note, RegionSpan, SongInfo, TempoPoint, TimeSig, TrackInfo

__all__ = ["DEFAULT_URL", "ArdourClient", "ArdourError", "notes_to_ardour_events", "infer_meter"]

DEFAULT_URL = os.environ.get("ARDOUR_MCP_URL", "http://127.0.0.1:4820/mcp")
HINT = "Is Ardour running with Preferences > Control Surfaces > MCP HTTP Server enabled?"
TRACK_KINDS = {"audio_track": "audio", "midi_track": "midi"}
# Saved tempo map vs. Ardour's live sample positions; more than this means the file is stale.
MAP_CHECK_SECONDS = 0.01


class ArdourError(RuntimeError):
    pass


def _leaf_error(exc: BaseException) -> BaseException:
    # anyio wraps transport errors in (nested) exception groups.
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return exc


def _is_user_marker(m: dict) -> bool:
    if m.get("isHidden") or m.get("boundary") == "end":
        return False
    if any(m.get(k) for k in ("isSessionRange", "isAutoLoop", "isAutoPunch", "isXrun", "isCue")):
        return False
    return bool(m.get("isMark") or m.get("isSection") or m.get("isRangeMarker"))


class ArdourClient:
    def __init__(self, url: str | None = None, session_file: str | Path | None = None,
                 timeout: float = 60.0):
        self.url = url or DEFAULT_URL
        # Override for the .ardour file; normally found from the session name.
        self.session_file = Path(session_file) if session_file else None
        self.timeout = timeout
        self._client: Client | None = None
        self._warnings: list[str] = []

    @property
    def warnings(self) -> list[str]:
        return list(self._warnings)

    def _warn(self, msg: str) -> None:
        if msg not in self._warnings:
            self._warnings.append(msg)

    # --- connection -------------------------------------------------------

    async def __aenter__(self) -> "ArdourClient":
        client = Client(self.url, read_timeout_seconds=self.timeout)
        try:
            await client.__aenter__()
        except Exception as e:
            raise ArdourError(
                f"Can't reach Ardour's MCP server at {self.url}. {HINT} ({_leaf_error(e)})"
            ) from None
        self._client = client
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        client, self._client = self._client, None
        if client is None:
            return
        # Passing the real exception in makes anyio wrap it in an ExceptionGroup,
        # so close as if clean and let the original exception carry on by itself.
        try:
            await client.__aexit__(None, None, None)
        except Exception:
            if exc is None:
                raise

    @asynccontextmanager
    async def _connected(self):
        """Reuse the open connection, or open one just for this block."""
        if self._client is not None:
            yield
        else:
            async with self:
                yield

    async def call(self, tool: str, args: dict | None = None) -> dict:
        """Call an Ardour tool and return its structured result."""
        if self._client is None:
            async with self:
                return await self.call(tool, args)
        try:
            result = await self._client.call_tool(tool, args or {})
        except MCPError as e:
            raise ArdourError(f"Ardour {tool} failed: {e.error.message}") from None
        except Exception as e:
            raise ArdourError(f"Lost connection to Ardour during {tool}. {HINT} ({_leaf_error(e)})") from None
        text = " ".join(getattr(c, "text", "") for c in (result.content or [])).strip()
        if result.is_error:
            raise ArdourError(f"Ardour {tool} failed: {text or 'unknown error'}")
        if result.structured_content is not None:
            return dict(result.structured_content)
        try:
            data = json.loads(text)
        except ValueError:
            return {"text": text}
        return data if isinstance(data, dict) else {"result": data}

    # --- reading ----------------------------------------------------------

    async def _list_tracks(self, include_hidden: bool = False) -> list[dict]:
        args = {"includeHidden": True} if include_hidden else {}
        return list((await self.call("tracks_list", args)).get("tracks", []))

    async def song_info(self, density: bool = True, skip_tracks: set[str] | None = None) -> SongInfo:
        """Tempo map, user markers, tracks with region spans and (MIDI) note density.

        `skip_tracks` (case-insensitive names) only skips reading notes, not regions.
        Sections are left empty for the analysis module to fill.
        """
        skip = {s.casefold() for s in (skip_tracks or set())}
        async with self._connected():
            info = await self.call("session_get_info")
            tracks = await self._list_tracks()
            markers = (await self.call("markers_list")).get("markers", [])

            raw_regions: list[tuple[dict, list[dict]]] = []
            for t in tracks:
                if t.get("type") not in TRACK_KINDS or t.get("hidden"):
                    continue
                try:
                    regs = (await self.call("track_get_regions", {"id": t["id"]})).get("regions", [])
                except ArdourError as e:
                    self._warn(f"Skipped track '{t.get('name')}': {e}")
                    continue
                raw_regions.append((t, regs))

            positions = [(m["bbt"], m["startSample"]) for m in markers if "bbt" in m and "startSample" in m]
            for _, regs in raw_regions:
                for r in regs:
                    positions.append((r["startBbt"], r["startSample"]))
                    positions.append((r["endBbt"], r["endSample"]))
            tempo = self._tempo_map(info, positions)

            def bar_of(bbt: dict) -> float:
                return round(bbt_to_bar(bbt, time_sig_at(tempo, bbt["bars"]).numerator), 4)

            song = SongInfo(tempo=tempo)
            song.markers = sorted(
                (Marker(m.get("name", ""), bar_of(m["bbt"])) for m in markers if _is_user_marker(m)),
                key=lambda m: m.bar,
            )

            end = next((m for m in markers if m.get("isSessionRange") and m.get("boundary") == "end"), None)
            if end:
                e = end["bbt"]
                song.length_bars = e["bars"] - 1 if (e["beats"], e["ticks"]) == (1, 0) else e["bars"]

            for t, regs in raw_regions:
                kind = TRACK_KINDS[t["type"]]
                live = [r for r in regs if not r.get("muted") and not r.get("hidden")]
                track = TrackInfo(t["name"], kind, [
                    RegionSpan(r.get("name", ""), bar_of(r["startBbt"]), bar_of(r["endBbt"])) for r in live
                ])
                if kind == "midi" and density and t["name"].casefold() not in skip:
                    track.density = await self._density(live, track.regions, tempo, song.length_bars)
                song.tracks.append(track)

            if not song.length_bars:
                ends = [r.end_bar for t in song.tracks for r in t.regions]
                song.length_bars = max(1, math.ceil(max(ends)) - 1) if ends else 0
        return song

    def _tempo_map(self, info: dict, positions: list[tuple[dict, int]]) -> list[TempoPoint]:
        sr = float(info.get("sampleRate") or 48000)
        bpm = float(info.get("tempoBpm") or 120)
        path = self.session_file or find_session_file(info.get("sessionName", ""))
        if path is not None:
            notes: list[str] = []
            try:
                tempo = parse_tempo_map(path, notes)
            except (OSError, ValueError) as e:
                self._warn(f"Couldn't read the tempo map from {path.name} ({e}).")
            else:
                for n in notes:
                    self._warn(n)
                self._warn(
                    f"Tempo map read from the saved session file ({path.name}). "
                    "Save in Ardour after changing tempo or time signature."
                )
                self._check_map(tempo, positions, sr)
                return tempo
        else:
            self._warn("Couldn't find the session file on disk.")
        ts, notes = infer_meter(positions, sr, bpm)
        for n in notes:
            self._warn(n)
        self._warn(
            f"Using {ts.numerator}/{ts.denominator} at {bpm:g} bpm for the whole song, guessed from "
            "region positions; the tempo map may be wrong. Set ARDOUR_SESSION_FILE to the .ardour file to fix this."
        )
        return [TempoPoint(1.0, bpm, ts)]

    def _check_map(self, tempo: list[TempoPoint], positions: list[tuple[dict, int]], sr: float) -> None:
        """Compare the saved map against where Ardour actually puts things right now."""
        worst_bar, worst = None, 0.0
        for bbt, sample in positions:
            bar = bbt_to_bar(bbt, time_sig_at(tempo, bbt["bars"]).numerator)
            off = abs(bar_to_seconds(bar, tempo) - sample / sr)
            if off > worst:
                worst_bar, worst = bbt["bars"], off
        if worst > MAP_CHECK_SECONDS:
            self._warn(
                f"The saved tempo map doesn't match the session (off by {worst:.2f}s around bar {worst_bar}). "
                "Save the session in Ardour (Ctrl+S) and try again."
            )

    async def _density(self, regions: list[dict], spans: list[RegionSpan], tempo: list[TempoPoint],
                       length_bars: int) -> list[int]:
        counts = [0] * length_bars
        for r, span in zip(regions, spans):
            data = await self.call("midi_note_get_json", {
                "regionId": r["regionId"], "timeSignature": "4/4", "ticksPerQuarter": IMPORT_TICKS_PER_QUARTER,
            })
            midi = data.get("midi", {})
            tpq = midi.get("ticks_per_quarter", IMPORT_TICKS_PER_QUARTER)
            # Asked for 4/4 so region-relative positions convert straight to quarters;
            # the song's own map then places them, even across meter changes.
            start_q = bar_to_quarters(span.start_bar, tempo)
            end_q = bar_to_quarters(span.end_bar, tempo)
            for ev in midi.get("midi_events", []):
                if "n" not in ev:
                    continue
                q = start_q + (ev["bar"] - 1) * 4 + (ev.get("b", 1) - 1) + ev.get("t", 0) / tpq
                if q < start_q - 1e-6 or q >= end_q - 1e-6:
                    continue
                idx = math.floor(quarters_to_bar(q, tempo) + 1e-6) - 1
                if idx < 0:
                    continue
                if idx >= len(counts):
                    counts.extend([0] * (idx + 1 - len(counts)))
                counts[idx] += 1
        return counts

    async def find_track(self, name: str) -> dict | None:
        """Case-insensitive track lookup (hidden tracks included); exact case wins."""
        tracks = await self._list_tracks(include_hidden=True)
        exact = [t for t in tracks if t.get("name") == name]
        loose = [t for t in tracks if str(t.get("name", "")).casefold() == name.casefold()]
        hit = (exact or loose or [None])[0]
        return {"id": hit["id"], "name": hit["name"], "type": hit["type"]} if hit else None

    # --- writing ----------------------------------------------------------

    async def ensure_midi_track(self, name: str) -> tuple[str, bool]:
        """Return (trackId, created), adding a MIDI track called `name` if there isn't one."""
        async with self._connected():
            found = await self.find_track(name)
            if found:
                if found["type"] != "midi_track":
                    kind = "bus" if found["type"] == "bus" else "audio track"
                    raise ArdourError(
                        f"'{found['name']}' already exists as a {kind}, not a MIDI track. Pick another name."
                    )
                return found["id"], False
            await self.call("tracks_add", {"type": "midi", "name": name})
            found = await self.find_track(name)
            if not found or found["type"] != "midi_track":
                raise ArdourError(f"Asked Ardour to add MIDI track '{name}' but can't find it afterwards.")
            return found["id"], True

    async def write_notes(self, track_id: str, start_bar: int, bars: int, notes: list[Note],
                          time_sig: TimeSig, name: str = "AI drums") -> dict:
        """Write notes as a new region covering bars [start_bar, start_bar + bars).

        Note.start_beats are quarters from the region start. Notes outside the
        region are dropped (with a warning).
        """
        if start_bar < 1 or bars < 1:
            raise ArdourError(f"Bad region: start_bar={start_bar}, bars={bars}.")
        length = bars * time_sig.beats_per_bar
        inside = [n for n in notes if -1e-9 <= n.start_beats < length - 1e-9]
        if len(inside) < len(notes):
            self._warn(f"Dropped {len(notes) - len(inside)} note(s) outside bars {start_bar}-{start_bar + bars - 1}.")
        if not inside:
            raise ArdourError("No notes to write.")
        # Ardour 9.8's import converts the region LENGTH to beats using the tempo
        # map from the session start, not from where the region sits (2 bars at
        # 160 bpm came out 120/160 short when the song starts at 120). So send the
        # length as "samples that the wanted beats take from bar 1". Regions can't
        # be stretched afterwards, so this has to be right on creation.
        info = await self.call("session_get_info")
        tempo = self._tempo_map(info, [])
        sr = float(info.get("sampleRate") or 48000)
        start_sample = round(bar_to_seconds(start_bar, tempo) * sr)
        quarters = bar_to_quarters(start_bar + bars, tempo) - bar_to_quarters(start_bar, tempo)
        end_sample = start_sample + round(bar_to_seconds(quarters_to_bar(quarters, tempo), tempo) * sr)
        payload: dict[str, Any] = {
            "trackId": track_id,
            "name": name,
            "startSample": start_sample,
            "endSample": end_sample,
            "midi": {
                "is_drum_mode": True,
                "time_signature": f"{time_sig.numerator}/{time_sig.denominator}",
                "ticks_per_quarter": IMPORT_TICKS_PER_QUARTER,
                "midi_events": notes_to_ardour_events(inside, time_sig),
            },
        }
        result = await self.call("midi_note_import_json_to_new_region_samples", payload)
        await self._check_region(track_id, name, start_sample, start_bar, bars)
        return result

    async def _check_region(self, track_id: str, name: str, start_sample: int, start_bar: int, bars: int) -> None:
        """Warn if Ardour's bar numbers for the new region don't match what we meant
        (usually a stale tempo map: the session wasn't saved after a tempo change)."""
        regions = (await self.call("track_get_regions", {"id": track_id})).get("regions", [])
        mine = [r for r in regions if r.get("name", "").startswith(name)
                and abs(int(r.get("startSample", -10**9)) - start_sample) <= 1]
        if not mine:
            self._warn(f"Couldn't find the new region at bar {start_bar} to check it.")
            return
        region = mine[-1]
        got = [(b["bars"], b["beats"], b["ticks"]) for b in (region["startBbt"], region["endBbt"])]
        if got != [(start_bar, 1, 0), (start_bar + bars, 1, 0)]:
            self._warn(
                f"Region meant for bars {start_bar}-{start_bar + bars - 1} landed at "
                f"{region['startBbt']['text']} -> {region['endBbt']['text']}. The saved tempo map "
                "may be out of date: save the session in Ardour and try again."
            )
