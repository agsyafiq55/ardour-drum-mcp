import copy
import json
import socket
from pathlib import Path

import pytest
from mcp.shared.exceptions import MCPError

from ardour_drum_mcp.ardour.client import ArdourClient, ArdourError, infer_meter, notes_to_ardour_events
from ardour_drum_mcp.ardour.session_file import find_session_file, parse_tempo_map
from ardour_drum_mcp.ardour.timing import bar_to_quarters, bar_to_seconds, quarters_to_bar
from ardour_drum_mcp.models import Note, TempoPoint, TimeSig

FIX = Path(__file__).parent / "fixtures" / "ardour"
SESSION_FILE = FIX / "test_song.ardour"
SONG_MAP = [
    TempoPoint(1.0, 120.0, TimeSig(3, 4)),
    TempoPoint(22.0, 160.0, TimeSig(4, 4)),
    TempoPoint(105.0, 130.0, TimeSig(4, 4)),
]


def sc(name: str) -> dict:
    return json.loads((FIX / f"{name}.json").read_text())["structuredContent"]


REGION_FIXTURES = {
    "Guitar L": "track_get_regions_Guitar_L",
    "Drums": "track_get_regions_Drums",
    "Drum Extra": "track_get_regions_Drum_Extra",
}


def all_positions(markers: list[dict] | None = None) -> list[tuple[dict, int]]:
    pos = [(m["bbt"], m["startSample"]) for m in (markers or sc("markers_list")["markers"])]
    for f in REGION_FIXTURES.values():
        for r in sc(f)["regions"]:
            pos += [(r["startBbt"], r["startSample"]), (r["endBbt"], r["endSample"])]
    return pos


class FakeArdour(ArdourClient):
    """Serves recorded fixtures instead of talking to Ardour."""

    def __init__(self, tracks=None, markers=None, **kw):
        super().__init__(url="http://fake", **kw)
        self.tracks = tracks if tracks is not None else copy.deepcopy(sc("tracks_list")["tracks"])
        self.markers = markers if markers is not None else sc("markers_list")["markers"]
        self.calls: list[tuple[str, dict]] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def call(self, tool, args=None):
        args = args or {}
        self.calls.append((tool, args))
        if tool == "session_get_info":
            return sc("session_get_info")
        if tool == "tracks_list":
            return {"tracks": self.tracks}
        if tool == "markers_list":
            return {"markers": self.markers}
        if tool == "track_get_regions":
            t = next(t for t in self.tracks if t["id"] == args["id"])
            if t["type"] == "bus":
                raise ArdourError("Ardour track_get_regions failed: Route is not a track")
            f = REGION_FIXTURES.get(t["name"])
            return sc(f) if f else {"id": t["id"], "regions": []}
        if tool == "midi_note_get_json":
            if args["regionId"] == "13093":
                return sc("midi_note_get_json_Drum_Extra")
            return {"midi": {"ticks_per_quarter": 1920, "midi_events": []}}
        if tool == "tracks_add":
            self.tracks.append({"id": "999", "name": args["name"], "type": "midi_track", "hidden": False})
            return {"ok": True}
        if tool == "midi_note_import_json_to_new_region_samples":
            return {"createdRegion": True, "region": {}, "summary": {}}
        raise AssertionError(f"unexpected tool {tool}")


# --- fixtures sanity --------------------------------------------------------

def test_fixtures_are_scrubbed():
    names = {t["name"] for t in sc("tracks_list")["tracks"]}
    assert {"Guitar L", "Guitar R", "Bass", "Vocals", "Drums", "Drum Extra"} <= names
    assert sc("session_get_info")["sessionName"] == "Test Song"


# --- tempo map ----------------------------------------------------------------

def test_parse_tempo_map_fixture():
    warnings: list[str] = []
    assert parse_tempo_map(SESSION_FILE, warnings) == SONG_MAP
    assert warnings == []


def test_parse_tempo_map_ramp_and_offbeat(tmp_path):
    p = tmp_path / "s.ardour"
    p.write_text("""<Session><TempoMap>
      <Tempos>
        <Tempo npm="100" enpm="140" note-type="4" type="Ramped" active="1" bbt="1|1|0"/>
        <Tempo npm="120" enpm="120" note-type="8" type="Constant" active="1" bbt="9|3|0"/>
        <Tempo npm="999" note-type="4" type="Constant" active="0" bbt="5|1|0"/>
      </Tempos>
      <Meters><Meter note-value="8" divisions-per-bar="6" bbt="1|1|0"/></Meters>
    </TempoMap></Session>""")
    warnings: list[str] = []
    pts = parse_tempo_map(p, warnings)
    # npm 120 eighths/min = 60 quarters/min; beat 3 of 6/8 = 2/6 through the bar
    assert pts == [TempoPoint(1.0, 100.0, TimeSig(6, 8)), TempoPoint(round(9 + 2 / 6, 6), 60.0, TimeSig(6, 8))]
    assert any("ramp" in w for w in warnings)
    assert any("isn't on beat 1" in w for w in warnings)


def test_parse_tempo_map_missing(tmp_path):
    p = tmp_path / "s.ardour"
    p.write_text("<Session/>")
    with pytest.raises(ValueError):
        parse_tempo_map(p)


def test_find_session_file(tmp_path, monkeypatch):
    monkeypatch.delenv("ARDOUR_SESSION_FILE", raising=False)
    cfg = tmp_path / "ardour9"
    cfg.mkdir()
    old, new = tmp_path / "old copy", tmp_path / "songs" / "Test Song"
    new.mkdir(parents=True)
    (new / "Test Song.ardour").write_text("<Session/>")
    # Newest entry points at a folder that no longer exists; the next one is used.
    (cfg / "recent").write_text(f"Test Song\n{old}\nOther\n{tmp_path}\nTest Song\n{new}\n")
    assert find_session_file("Test Song", [tmp_path / "missing", cfg]) == new / "Test Song.ardour"
    assert find_session_file("Nope", [cfg]) is None
    monkeypatch.setenv("ARDOUR_SESSION_FILE", "/x/y.ardour")
    assert find_session_file("Test Song", [cfg]) == Path("/x/y.ardour")


def test_find_session_file_renamed_copy(tmp_path, monkeypatch):
    # A copied session keeps its internal name but its .ardour file is renamed;
    # the copy (newest recent entry) must win over the original.
    monkeypatch.delenv("ARDOUR_SESSION_FILE", raising=False)
    cfg = tmp_path / "ardour9"
    cfg.mkdir()
    orig, copy = tmp_path / "Test Song", tmp_path / "Test Song copy"
    orig.mkdir()
    copy.mkdir()
    (orig / "Test Song.ardour").write_text("<Session/>")
    (copy / "Renamed.ardour").write_text("<Session/>")
    (copy / "Renamed.ardour.bak").write_text("<Session/>")
    (cfg / "recent").write_text(f"Test Song\n{copy}\nTest Song\n{orig}\n")
    assert find_session_file("Test Song", [cfg]) == copy / "Renamed.ardour"


def test_bar_quarter_second_conversions():
    assert bar_to_quarters(22, SONG_MAP) == 63
    assert bar_to_quarters(105, SONG_MAP) == 395
    assert quarters_to_bar(395 + 6, SONG_MAP) == 106.5
    assert bar_to_seconds(22, SONG_MAP) == pytest.approx(31.5)
    assert bar_to_seconds(105, SONG_MAP) == pytest.approx(7488000 / 48000)


# --- meter inference (fallback) -----------------------------------------------

def test_infer_meter_fixtures():
    ts, warnings = infer_meter(all_positions(), 48000, 120)
    assert ts == TimeSig(3, 4)
    # 130 bpm from bar 105 breaks the single-tempo assumption
    assert any("bar 113" in w for w in warnings)


def test_infer_meter_simple_cases():
    sr = 48000

    def pos(bar, bpb, bpm):
        return ({"bars": bar, "beats": 1, "ticks": 0}, round((bar - 1) * bpb * 60 / bpm * sr))

    assert infer_meter([pos(5, 4, 120), pos(9, 4, 120)], sr, 120) == (TimeSig(4, 4), [])
    assert infer_meter([pos(3, 3.5, 140)], sr, 140) == (TimeSig(7, 8), [])
    ts, w = infer_meter([], sr, 120)
    assert ts == TimeSig() and w


# --- song_info ----------------------------------------------------------------

def user_markers() -> list[dict]:
    base = sc("markers_list")["markers"]
    mark = {**base[1], "name": "Verse", "types": ["mark"], "isAutoLoop": False, "isMark": True,
            "boundary": "start", "bbt": {"bars": 22, "beats": 1, "ticks": 0}, "startSample": 1512000}
    section = {**mark, "name": "Chorus", "isMark": False, "isSection": True,
               "bbt": {"bars": 38, "beats": 3, "ticks": 960}, "startSample": 2709000}
    hidden = {**mark, "name": "Hidden", "isHidden": True}
    xrun = {**mark, "name": "xrun1", "isXrun": True}
    return [base[0], section, mark, hidden, xrun, *base[1:]]


async def test_song_info_from_fixtures():
    a = FakeArdour(markers=user_markers(), session_file=SESSION_FILE)
    song = await a.song_info()
    assert song.tempo == SONG_MAP
    assert song.length_bars == 132
    assert song.sections == []
    assert [(m.name, m.bar) for m in song.markers] == [("Verse", 22.0), ("Chorus", 38.625)]

    tracks = {t.name: t for t in song.tracks}
    assert "Master" not in tracks
    assert tracks["Guitar L"].kind == "audio" and tracks["Guitar L"].density == []
    assert [(r.start_bar, r.end_bar) for r in tracks["Guitar L"].regions] == [
        (26.0, 85.0), (86.0, 105.0), (105.0005, 132.9999)]
    extra = tracks["Drum Extra"]
    assert extra.kind == "midi" and extra.regions[0].start_bar == 105.0
    assert len(extra.density) == 132
    assert [i + 1 for i, n in enumerate(extra.density) if n] == [105, 107, 109, 111]
    assert len(tracks["Drums"].regions) == 20
    assert not any("doesn't match" in w for w in a.warnings)
    assert any("saved session file" in w for w in a.warnings)
    assert ("midi_note_get_json", {"regionId": "13093", "timeSignature": "4/4", "ticksPerQuarter": 1920}) in a.calls


async def test_song_info_skip_density():
    a = FakeArdour(session_file=SESSION_FILE)
    song = await a.song_info(skip_tracks={"drum extra"})
    tracks = {t.name: t for t in song.tracks}
    assert tracks["Drum Extra"].density == [] and len(tracks["Drums"].density) == 132
    song = await FakeArdour(session_file=SESSION_FILE).song_info(density=False)
    assert all(t.density == [] for t in song.tracks)


async def test_song_info_falls_back_without_session_file(tmp_path):
    a = FakeArdour(session_file=tmp_path / "gone.ardour")
    song = await a.song_info(density=False)
    assert song.tempo == [TempoPoint(1.0, 120.0, TimeSig(3, 4))]
    assert any("tempo map may be wrong" in w for w in a.warnings)


async def test_song_info_flags_stale_tempo_map(tmp_path):
    stale = tmp_path / "stale.ardour"
    stale.write_text("""<Session><TempoMap><Tempos>
      <Tempo npm="120" note-type="4" type="Constant" active="1" bbt="1|1|0"/></Tempos>
      <Meters><Meter note-value="4" divisions-per-bar="3" bbt="1|1|0"/></Meters></TempoMap></Session>""")
    a = FakeArdour(session_file=stale)
    await a.song_info(density=False)
    assert any("doesn't match the session" in w for w in a.warnings)


# --- events -----------------------------------------------------------------

def ev(notes, ts):
    return [(e["bar"], e["b"], e["t"]) for e in notes_to_ardour_events(notes, ts)]


def n(start, pitch=36, length=0.25, vel=100, ch=9):
    return Note(pitch, start, length, vel, ch)


def test_events_4_4():
    out = notes_to_ardour_events([n(1.25, 38, 0.125, 200)], TimeSig(4, 4))
    assert out == [{"bar": 1, "b": 2, "t": 480, "n": 38, "v": 127, "l": 0.125}]
    assert ev([n(4.0), n(15.875)], TimeSig(4, 4)) == [(2, 1, 0), (4, 4, 1680)]


def test_events_3_4_and_triplets():
    assert ev([n(3.0)], TimeSig(3, 4)) == [(2, 1, 0)]
    assert ev([n(1 / 3), n(2 / 3)], TimeSig(3, 4)) == [(1, 1, 640), (1, 1, 1280)]


def test_events_6_8_uses_eighth_beats():
    # Beat = eighth, but t stays in quarter ticks (matches Ardour's own export).
    assert ev([n(0.75), n(2.5), n(3.0)], TimeSig(6, 8)) == [(1, 2, 480), (1, 6, 0), (2, 1, 0)]


def test_events_channel_and_order():
    out = notes_to_ardour_events([n(1.0, ch=0), n(0.0)], TimeSig())
    assert "channel" not in out[0] and out[1]["channel"] == 1


# --- tracks and writing -------------------------------------------------------

async def test_find_track_case_insensitive():
    a = FakeArdour()
    assert await a.find_track("drums") == {"id": "4865", "name": "Drums", "type": "midi_track"}
    assert await a.find_track("nope") is None


async def test_ensure_midi_track_finds_existing():
    a = FakeArdour()
    assert await a.ensure_midi_track("DRUMS") == ("4865", False)
    assert not any(c[0] == "tracks_add" for c in a.calls)


async def test_ensure_midi_track_creates():
    a = FakeArdour()
    assert await a.ensure_midi_track("AI Drums") == ("999", True)
    assert ("tracks_add", {"type": "midi", "name": "AI Drums"}) in a.calls


@pytest.mark.parametrize("name", ["Bass", "master"])
async def test_ensure_midi_track_name_clash(name):
    with pytest.raises(ArdourError, match="already exists"):
        await FakeArdour().ensure_midi_track(name)


async def test_write_notes_payload():
    a = FakeArdour(session_file=FIX / "test_song.ardour")
    res = await a.write_notes("4865", 22, 2, [n(0.0), n(1.25, 38), n(8.0)], TimeSig(4, 4))
    assert res["createdRegion"] is True
    args = next(args for tool, args in a.calls if tool == "midi_note_import_json_to_new_region_samples")
    # bar 22 is at 31.5 s. The region is 8 quarters long, but Ardour converts the
    # length with the tempo at the song start (120 bpm), so 8 quarters = 4 s, not
    # the real 3 s at 160 bpm. 48 kHz.
    assert {k: args[k] for k in ("trackId", "name", "startSample", "endSample")} == {
        "trackId": "4865", "name": "AI drums", "startSample": 1512000, "endSample": 1512000 + 192000}
    midi = args["midi"]
    assert midi["is_drum_mode"] and midi["time_signature"] == "4/4" and midi["ticks_per_quarter"] == 1920
    assert [(e["bar"], e["b"], e["t"]) for e in midi["midi_events"]] == [(1, 1, 0), (1, 2, 480)]
    assert any("Dropped 1 note" in w for w in a.warnings)


def _region(start_sample, start, end):
    return {"regionId": "900", "name": "AI drums", "startSample": start_sample,
            "startBbt": {"bars": start[0], "beats": start[1], "ticks": start[2], "text": "%d|%d|%d" % start},
            "endBbt": {"bars": end[0], "beats": end[1], "ticks": end[2], "text": "%d|%d|%d" % end}}


class _WithRegion(FakeArdour):
    region: dict = {}

    async def call(self, tool, args=None):
        if tool == "track_get_regions" and (args or {}).get("id") == "ai":
            self.calls.append((tool, args))
            return {"regions": [self.region]}
        return await super().call(tool, args)


async def test_write_notes_region_check_ok():
    a = _WithRegion(session_file=FIX / "test_song.ardour")
    a.region = _region(1512000, (22, 1, 0), (24, 1, 0))
    await a.write_notes("ai", 22, 2, [n(0.0)], TimeSig(4, 4))
    assert not any("landed at" in w for w in a.warnings)


async def test_write_notes_region_check_warns_on_mismatch():
    # What a stale tempo map looks like: Ardour puts the region somewhere else.
    a = _WithRegion(session_file=FIX / "test_song.ardour")
    a.region = _region(1512000, (22, 1, 0), (23, 3, 0))
    await a.write_notes("ai", 22, 2, [n(0.0)], TimeSig(4, 4))
    assert any("landed at 22|1|0 -> 23|3|0" in w for w in a.warnings)


async def test_write_notes_empty():
    with pytest.raises(ArdourError):
        await FakeArdour().write_notes("1", 1, 1, [], TimeSig())


# --- errors -----------------------------------------------------------------

def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def test_unreachable_server_has_friendly_error():
    a = ArdourClient(f"http://127.0.0.1:{free_port()}/mcp")
    with pytest.raises(ArdourError, match="MCP HTTP Server"):
        async with a:
            pass
    with pytest.raises(ArdourError, match="Can't reach"):
        await a.call("session_get_info")


class _Result:
    def __init__(self, structured=None, text="", is_error=False):
        self.structured_content = structured
        self.content = [type("T", (), {"text": text})()]
        self.is_error = is_error


class _StubMcp:
    def __init__(self, outcome):
        self.outcome = outcome

    async def call_tool(self, name, args):
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


@pytest.mark.parametrize("outcome, expected", [
    (_Result({"a": 1}), {"a": 1}),
    (_Result(None, '{"b": 2}'), {"b": 2}),
])
async def test_call_results(outcome, expected):
    a = ArdourClient("http://fake")
    a._client = _StubMcp(outcome)
    assert await a.call("x") == expected


@pytest.mark.parametrize("outcome, match", [
    (MCPError(code=-32602, message="Route is not a track"), "Route is not a track"),
    (_Result(None, "boom", is_error=True), "boom"),
    (ConnectionError("reset"), "Lost connection"),
])
async def test_call_errors(outcome, match):
    a = ArdourClient("http://fake")
    a._client = _StubMcp(outcome)
    with pytest.raises(ArdourError, match=match):
        await a.call("track_get_regions", {"id": "1"})
