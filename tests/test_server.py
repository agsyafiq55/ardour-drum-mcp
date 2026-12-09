import re
import sys

import pytest
from mcp import Client, StdioServerParameters

from ardour_drum_mcp.ardour.client import ArdourError
from ardour_drum_mcp.kits.loader import load_kit
from ardour_drum_mcp.models import RegionSpan, SongInfo, TempoPoint, TimeSig, TrackInfo
from ardour_drum_mcp.patterns.library import PatternLibrary
from ardour_drum_mcp.server import build_server

FOUR = TimeSig(4, 4)
THREE = TimeSig(3, 4)

GROOVE_34 = """
id: test_blast_34
style: traditional_blast
bpm: 100-200
time_sig: 3/4
K: x.x.|x.x.|x.x.
S: .x.x|.x.x|.x.x
R: x...|x...|x...
"""

FILL_34 = """
id: test_fill_34
style: fill
kind: fill
time_sig: 3/4
S: xxxx|xxxx|XXXX
"""


def make_song() -> SongInfo:
    def t(name, kind, *spans, density=()):
        regions = [RegionSpan(f"{name}-{i}", a, b) for i, (a, b) in enumerate(spans)]
        return TrackInfo(name, kind, regions, list(density))

    return SongInfo(
        tempo=[TempoPoint(1, 120, THREE), TempoPoint(22, 160, FOUR), TempoPoint(105, 130, FOUR)],
        tracks=[
            t("Guitar L", "audio", (1, 25.5), (26, 133)),
            t("Guitar R", "audio", (9, 133)),
            t("Bass", "audio", (22, 133)),
            t("Vocals", "audio", (41, 105)),
            t("Drums", "midi", (1, 133), density=[30] * 132),
        ],
        length_bars=132,
    )


class FakeArdourClient:
    def __init__(self, song: SongInfo | None = None, fail: str | None = None):
        self.song = song or make_song()
        self.fail = fail
        self.warnings = ["fake warning: tempo map read from session file"]
        self.writes: list[dict] = []
        self.ensured: list[str] = []
        self.song_info_calls: list[dict] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def song_info(self, density=True, skip_tracks=None):
        if self.fail:
            raise ArdourError(self.fail)
        self.song_info_calls.append({"density": density})
        return self.song

    async def find_track(self, name):
        for track in self.song.tracks:
            if track.name == name:
                return {"id": f"id-{name}", "name": name, "type": track.kind}
        return None

    async def ensure_midi_track(self, name):
        self.ensured.append(name)
        found = await self.find_track(name)
        return (found["id"], False) if found else (f"id-{name}", True)

    async def write_notes(self, track_id, start_bar, bars, notes, time_sig, name="AI drums"):
        self.writes.append(
            dict(track_id=track_id, start_bar=start_bar, bars=bars, notes=notes, time_sig=time_sig, name=name)
        )
        return {"ok": True}


@pytest.fixture(scope="module")
def library(tmp_path_factory):
    folder = tmp_path_factory.mktemp("patterns")
    (folder / "groove34.txt").write_text(GROOVE_34)
    (folder / "fill34.txt").write_text(FILL_34)
    lib = PatternLibrary(dirs=[folder])
    assert not lib.errors
    return lib


@pytest.fixture
def fake():
    return FakeArdourClient()


@pytest.fixture
def server(fake, library):
    return build_server(make_client=lambda: fake, library=library, kit=load_kit("gm"))


async def call(server, tool, **args):
    async with Client(server) as client:
        result = await client.call_tool(tool, args)
    text = "\n".join(c.text for c in result.content)
    return result.is_error, text


async def test_list_patterns(server):
    err, text = await call(server, "list_patterns")
    assert not err
    assert "trad_blast_ride" in text and "test_blast_34" in text
    assert "Styles: " in text and "traditional_blast" in text

    err, text = await call(server, "list_patterns", time_sig="3/4")
    lines = [l for l in text.splitlines() if l.startswith("  ")]
    assert lines and all("  3/4" in l for l in lines)
    assert "  test_blast_34  " in text and "  trad_blast_ride  " not in text
    assert "Styles with 3/4 patterns:" in text

    err, text = await call(server, "list_patterns", time_sig="three")
    assert err and "3/4" in text


async def test_get_pattern(server):
    err, text = await call(server, "get_pattern", pattern_id="trad_blast_ride")
    assert not err
    assert "style: traditional_blast" in text
    assert "K: x.x.x.x.x.x.x.x." in text


async def test_unknown_pattern_id(server, fake):
    err, text = await call(server, "get_pattern", pattern_id="trad_blast_rid")
    assert err and "trad_blast_ride" in text  # suggestion

    err, text = await call(
        server, "generate_drums", sections=[{"start_bar": 22, "bars": 4, "pattern_id": "nope_blast"}]
    )
    assert err and "No pattern with id 'nope_blast'" in text
    assert fake.writes == []


async def test_song_overview(server, fake):
    err, text = await call(server, "song_overview")
    assert not err, text
    assert "Tempo map: bars 1-21: 3/4 @120 | 22-104: 4/4 @160 | 105-132: 4/4 @130" in text
    assert "Length: 132 bars" in text
    assert "Markers: none" in text
    assert "Guitar L (audio): 1-25, 26-132" in text
    assert "Drums (midi): 1-132" in text
    assert "3/4 @120" in text and "Drums 30/bar" in text
    assert "fake warning" in text
    assert fake.song_info_calls == [{"density": True}]
    # Every suggested section starts at one of the tempo changes or stays inside a segment.
    assert "bars 22-" in text and "bars 105-" in text


async def test_preview_does_not_write(server, fake):
    err, text = await call(
        server,
        "generate_drums",
        sections=[
            {"start_bar": 1, "bars": 8, "style": "traditional_blast"},
            {"start_bar": 22, "bars": 8, "pattern_id": "trad_blast_ride", "fill_last_bar": True},
        ],
    )
    assert not err, text
    assert fake.writes == [] and fake.ensured == []
    assert fake.song_info_calls == [{"density": False}]
    assert "bars 1-8 (8) 3/4 @120: " in text
    assert "bars 22-29 (8) 4/4 @160: trad_blast_ride [traditional_blast 160-240bpm], crash on 22, fill " in text
    assert "(bars 9-21 left empty)" in text
    assert "Total:" in text
    assert " in 3/4:" in text and "trad_blast_ride in 4/4:" in text


async def test_3_4_section_gets_3_4_pattern_and_fill(server, library):
    err, text = await call(
        server,
        "generate_drums",
        sections=[{"start_bar": 1, "bars": 8, "style": "traditional_blast", "fill_last_bar": True}],
    )
    assert not err, text
    line = next(l for l in text.splitlines() if l.startswith("  bars 1-8 "))
    groove_id = line.split(": ", 1)[1].split(" ")[0]
    fill_id = re.search(r"fill (\S+) in bar 8", line).group(1)
    assert library.get(groove_id).time_sig == THREE
    assert library.get(groove_id).style == "traditional_blast"
    assert library.get(fill_id).time_sig == THREE
    assert "is a 4/4 pattern" not in text


async def test_4_4_pattern_in_3_4_warns(server):
    err, text = await call(
        server, "generate_drums", sections=[{"start_bar": 1, "bars": 4, "pattern_id": "trad_blast_ride"}]
    )
    assert not err
    assert "trad_blast_ride is a 4/4 pattern but bars 1-4 is 3/4" in text
    assert "last 1 beat of each pattern bar get dropped" in text
    assert "outside trad_blast_ride's 160-240bpm range" in text


async def test_no_pattern_in_meter(server, library):
    in_34 = {g.style for g in library.list(kind="groove", time_sig=THREE)}
    missing = sorted(set(library.styles()) - in_34 - {"fill"})
    if not missing:
        pytest.skip("every style has a 3/4 groove")
    err, text = await call(server, "generate_drums", sections=[{"start_bar": 1, "bars": 4, "style": missing[0]}])
    assert err
    assert f"{missing[0]!r} has no groove patterns in 3/4" in text
    assert "traditional_blast" in text


async def test_write_one_region_per_section(server, fake):
    err, text = await call(
        server,
        "generate_drums",
        sections=[
            {"start_bar": 1, "bars": 8, "style": "traditional_blast"},
            {"start_bar": 22, "bars": 8, "pattern_id": "trad_blast_ride", "fill_last_bar": True},
        ],
        write=True,
    )
    assert not err, text
    assert fake.ensured == ["AI Drums"]
    assert [(w["start_bar"], w["bars"], w["time_sig"]) for w in fake.writes] == [(1, 8, THREE), (22, 8, FOUR)]
    for w in fake.writes:
        assert w["track_id"] == "id-AI Drums"
        starts = [n.start_beats for n in w["notes"]]
        assert min(starts) == 0  # relative to the region start
        assert max(starts) < w["bars"] * w["time_sig"].beats_per_bar
    assert "new track" in text and "drum plugin" in text
    assert "region bars 1-8 (3/4)" in text and "region bars 22-29 (4/4)" in text


async def test_section_after_a_fill_starts_with_crash_only(server, fake):
    err, text = await call(
        server,
        "generate_drums",
        sections=[
            {"start_bar": 22, "bars": 4, "pattern_id": "trad_blast_ride", "fill_last_bar": True},
            {"start_bar": 26, "bars": 4, "pattern_id": "trad_blast_ride"},
            {"start_bar": 31, "bars": 2, "pattern_id": "trad_blast_ride"},
        ],
        write=True,
        humanize=0,
    )
    assert not err, text
    downbeats = [sorted(n.pitch for n in w["notes"] if n.start_beats == 0) for w in fake.writes]
    gm_kick, gm_crash, gm_ride = 36, 49, 51
    assert downbeats[1] == [gm_kick, gm_crash]  # right after the fill: no ride
    assert downbeats[2] == [gm_kick, gm_crash, gm_ride]  # gap before it: no fill, ride stays


async def test_humanize_settings_in_preview_and_flat_kick(server, fake):
    section = [{"start_bar": 22, "bars": 2, "pattern_id": "trad_blast_ride"}]
    err, text = await call(server, "generate_drums", sections=section)
    assert not err and "Humanize: 6 (" in text and "kick velocity flat" not in text
    err, text = await call(server, "generate_drums", sections=section, humanize=0)
    assert "Humanize: off" in text

    err, text = await call(server, "generate_drums", sections=section, flat_kick=True, write=True)
    assert not err and "kick velocity flat" in text
    kicks = [n for n in fake.writes[-1]["notes"] if n.pitch == 36]
    assert kicks and {n.velocity for n in kicks} <= {100, 124}  # grid kick, crash kick
    starts = [n.start_beats for n in fake.writes[-1]["notes"]]
    assert any(s != round(s * 4) / 4 for s in starts)  # timing is humanized


async def test_write_to_existing_track_mentions_old_regions(server, fake):
    err, text = await call(
        server,
        "generate_drums",
        sections=[{"start_bar": 22, "bars": 4, "pattern_id": "trad_blast_ride"}],
        track="Drums",
        write=True,
    )
    assert not err
    assert "new track" not in text
    assert "'Drums' already had regions in bars 1-132" in text


async def test_section_crossing_meter_change_rejected(server, fake):
    err, text = await call(
        server,
        "generate_drums",
        sections=[{"start_bar": 17, "bars": 8, "style": "traditional_blast"}],
        write=True,
    )
    assert err
    assert "crosses a time-signature change at bar 22 (3/4 -> 4/4)" in text
    assert "bars 17-21 and bars 22-24" in text
    assert fake.writes == []


async def test_tempo_only_change_is_fine(server):
    err, text = await call(
        server, "generate_drums", sections=[{"start_bar": 97, "bars": 16, "pattern_id": "trad_blast_ride"}]
    )
    assert not err, text
    assert "4/4 @160" in text and "tempo changes to 130 at bar 105" in text


async def test_overlapping_sections_rejected(server, fake):
    err, text = await call(
        server,
        "generate_drums",
        sections=[
            {"start_bar": 22, "bars": 8, "style": "traditional_blast"},
            {"start_bar": 28, "bars": 8, "style": "traditional_blast"},
        ],
    )
    assert err and "overlap" in text
    assert fake.song_info_calls == []  # rejected before talking to Ardour


async def test_section_needs_pattern_or_style(server):
    err, text = await call(server, "generate_drums", sections=[{"start_bar": 22, "bars": 8}])
    assert err and "pattern_id or a style" in text


async def test_ardour_error_surfaced(library):
    fake = FakeArdourClient(fail="Can't reach Ardour at http://127.0.0.1:4820/mcp. Is Ardour running?")
    server = build_server(make_client=lambda: fake, library=library, kit=load_kit("gm"))
    err, text = await call(server, "song_overview")
    assert err and "Is Ardour running?" in text
    err, text = await call(
        server, "generate_drums", sections=[{"start_bar": 1, "bars": 4, "style": "traditional_blast"}]
    )
    assert err and "Is Ardour running?" in text


async def test_stdio_entry_point():
    params = StdioServerParameters(command=sys.executable, args=["-m", "ardour_drum_mcp"])
    async with Client(params) as client:
        tools = await client.list_tools()
    names = {t.name for t in tools.tools}
    assert {"song_overview", "list_patterns", "get_pattern", "generate_drums"} <= names
