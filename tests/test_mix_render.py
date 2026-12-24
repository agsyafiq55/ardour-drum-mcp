"""Session edits and rendering, with a stand-in for Ardour's export tool."""

import copy
import stat
import sys
import xml.etree.ElementTree as ET

import numpy as np
import pytest
import soundfile as sf

from ardour_drum_mcp.mixing import render as rn
from ardour_drum_mcp.mixing import session_xml as sx

SEC = sx.SUPERCLOCK


def _route(name, rid, flags, kind="audio", outs=2, to="Master", feeds=(), procs="", playlist=""):
    ports = "".join(
        f'<Port name="{name}/audio_out {k + 1}" type="audio" direction="Output">'
        + (f'<Connection other="{to}/audio_in {k + 1}"/>' if to else "") + "</Port>" for k in range(outs))
    ins = "".join(f'<Connection other="{f}"/>' for f in feeds)
    return f"""<Route id="{rid}" name="{name}" default-type="{kind}" active="1" {playlist}>
      <PresentationInfo order="0" flags="{flags}"/>
      <Controllable name="solo" id="{rid}1" value="0" self-solo="0" soloed-by-upstream="0" soloed-by-downstream="0"/>
      <IO name="{name}" direction="Input"><Port name="{name}/audio_in 1" type="audio" direction="Input">{ins}</Port></IO>
      <IO name="{name}" direction="Output">{ports}</IO>
      <MuteMaster mute-point="PostFader,Main" muted="0"/>
      <Controllable name="mute" id="{rid}2" value="0"/>
      <Processor id="{rid}3" name="player" type="diskreader" active="1"/>{procs}
      <Processor id="{rid}4" name="Amp" type="amp" active="1"><Controllable name="gaincontrol" value="0.5"/></Processor>
      <Processor id="{rid}5" name="{name}" type="main-outs" active="1"><PannerShell bypassed="0"/></Processor>
    </Route>"""


SAMPLER = """<Processor id="77" name="Sampler" type="lv2" active="1" unique-id="x"><ConfiguredOutput>
  <Channels type="audio" count="3"/></ConfiguredOutput><lv2 state-dir="state1"><Port symbol="gain" value="1"/></lv2></Processor>
  <Processor id="78" name="Reverb" type="vst3" active="1"/>"""
LIMITER = '<Processor id="79" name="Limiter" type="lv2" active="1"/>'

# 120 bpm for 4 quarters (2 s), then 60 bpm.
TEMPO = f"""<TempoMap><Tempos>
  <Tempo npm="120" enpm="120" note-type="4" type="Constant" active="1" sclock="0" quarters="0:0" bbt="1|1|0"/>
  <Tempo npm="60" enpm="60" note-type="4" type="Constant" active="1" sclock="{2 * SEC}" quarters="4:0" bbt="2|1|0"/>
  </Tempos><Meters><Meter note-value="4" divisions-per-bar="4" bbt="1|1|0"/></Meters></TempoMap>"""

SESSION = f"""<Session name="Song" id-counter="5000" sample-rate="48000">
  <Sources><Source id="300" name="beat.mid" type="midi"/></Sources>
  <Locations>
    <Location id="1" name="session" start="a0" end="a{4 * SEC}" flags="IsSessionRange"/>
    <Location id="2" name="Verse" start="a0" end="a0" flags="IsMark"/>
    <Location id="3" name="Chorus" start="a{2 * SEC}" end="a0" flags="IsMark"/>
  </Locations>
  <Routes>
    {_route("Master", 10, "MasterOut", to="", procs=LIMITER)}
    {_route("Beat", 20, "MidiTrack", kind="midi", outs=3, to="Snare", procs=SAMPLER, playlist='midi-playlist="400"')}
    {_route("Snare", 30, "AudioTrack", feeds=("Beat/audio_out 1",))}
    {_route("Lead Gtr", 40, "AudioTrack", playlist='audio-playlist="401"')}
    {_route("Vox", 50, "AudioTrack", playlist='audio-playlist="402"')}
    {_route("Unused Bass", 60, "AudioTrack", playlist='audio-playlist="403"')}
    {_route("Plate", 70, "AudioBus")}
  </Routes>
  <Playlists>
    <Playlist id="400" type="midi"><Region name="b" muted="0" source-0="300" length="b7680@b0"/></Playlist>
    <Playlist id="401" type="audio"><Region name="g" muted="0" length="a{6 * SEC}@a0"/></Playlist>
    <Playlist id="402" type="audio"><Region name="v" muted="0" length="a{SEC}@a0"/></Playlist>
    <Playlist id="403" type="audio"/>
  </Playlists>
  {TEMPO}
</Session>"""

# Writes a tone as long as the session range, one channel per Master output, then exits with $FAKE_EXIT.
FAKE_TOOL = f"""#!{sys.executable}
import os, sys, xml.etree.ElementTree as ET
import numpy as np, soundfile as sf
out, folder, name = sys.argv[4:7]
root = ET.parse(f"{{folder}}/{{name}}.ardour").getroot()
loc = next(l for l in root.iter("Location") if l.get("flags") == "IsSessionRange")
seconds = (int(loc.get("end")[1:]) - int(loc.get("start")[1:])) / {SEC}
master = next(r for r in root.find("Routes") if r.get("name") == "Master")
channels = len(next(i for i in master.findall("IO") if i.get("direction") == "Output"))
config = os.environ["XDG_CONFIG_HOME"] + "/ardour9"
assert open(config + "/config").read() == "settings"
with open(config + "/recent", "a") as f: f.write(folder)  # as Ardour does
with open(os.environ["FAKE_LOG"], "a") as f: f.write(name + "\\n")
if os.environ.get("FAKE_SHORT"): seconds /= 2
level = 0 if name.startswith(os.environ.get("FAKE_SILENT", "-")) else 0.1
t = np.arange(int(seconds * 48000)) / 48000
sf.write(out, np.repeat((level * np.sin(2764 * t))[:, None], channels, axis=1), 48000, subtype="FLOAT")
sys.exit(int(os.environ.get("FAKE_EXIT", 0)))
"""


@pytest.fixture
def root():
    return ET.fromstring(SESSION)


@pytest.fixture
def project(tmp_path, monkeypatch):
    song = tmp_path / "song"
    for d in ("interchange/Song/audiofiles", "interchange/Song/midifiles", "plugins/77/state1"):
        (song / d).mkdir(parents=True)
    (song / "interchange/Song/audiofiles/gtr.wav").write_bytes(b"audio")
    (song / "interchange/Song/midifiles/beat.mid").write_bytes(b"notes")
    (song / "plugins/77/state1/state.ttl").write_text("kit A")
    (song / "Song.ardour").write_text(SESSION)
    tool = tmp_path / "export"
    tool.write_text(FAKE_TOOL)
    tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
    config = tmp_path / "home/ardour9"
    config.mkdir(parents=True)
    (config / "config").write_text("settings")
    (config / "recent").write_text("Song\n/song\n")
    monkeypatch.setattr(rn, "default_config_dirs", lambda: [config])
    monkeypatch.setenv(rn.ENV_EXPORT_TOOL, str(tool))
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "log"))
    return song


def run(song, **kw):
    log = song.parent / "log"
    log.unlink(missing_ok=True)
    done = rn.render(song / "Song.ardour", song, song.parent / "cache", song.parent / "out", **kw)
    return done, log.read_text().split()


# ---- session edits ----


@pytest.mark.parametrize("name, group", [
    ("KDrumInside", "drums"), ("OHLeft", "drums"), ("Bass Drum", "drums"), ("SnareTop", "drums"), ("FTom1", "drums"),
    ("Bass Guitar", "bass"), ("Bass DI", "bass"), ("Rhythm 2", "guitars"), ("Lead Gtr", "guitars"),
    ("Vox Backup", "vocals"), ("Vocals 1", "vocals"), ("Synth Pad", "keys"), ("Guitar1", "guitars"),
    ("Gtr2", "guitars"), ("Vox1", "vocals"), ("Kick2", "drums"), ("Bass2", "bass"), ("OH1", "drums"), ("Audio 4", None), ("Cohort", None)])
def test_guess_group(name, group):
    assert sx.guess_group(name) == group


def test_group_tracks_follows_routing_and_skips_empty(root):
    groups = sx.group_tracks(root)
    assert groups == {"drums": ["Beat", "Snare"], "guitars": ["Lead Gtr"], "vocals": ["Vox"]}
    assert sx.group_tracks(root, {"keys": ["Beat"]})["keys"] == ["Beat", "Snare"]
    with pytest.raises(ValueError, match="No track called Nope"):
        sx.group_tracks(root, {"drums": ["Nope"]})


def test_keep_only_mutes_other_tracks_but_not_buses(root):
    sx.keep_only(root, ["Vox"])
    muted = {r.get("name") for r in sx.routes(root) if r.find("MuteMaster").get("muted") == "1"}
    assert muted == {"Beat", "Snare", "Lead Gtr", "Unused Bass"}
    assert not any(sx.is_plugin(p) for p in sx.route(root, "Beat").findall("Processor"))
    assert "PreFader" in sx.route(root, "Beat").find("MuteMaster").get("mute-point")


def test_freeze_only_wires_the_instrument_straight_to_master(root):
    assert sx.freeze_only(root, "Beat") == 3
    assert [r.get("name") for r in sx.routes(root)] == ["Master", "Beat"]
    beat, master = sx.route(root, "Beat"), sx.master(root)
    assert [p.get("name") for p in beat.findall("Processor") if sx.is_plugin(p)] == ["Sampler"]
    assert not any(sx.is_plugin(p) for p in master.findall("Processor"))
    assert [p.find("Connection").get("other") for p in sx.io(beat, "Output")] == [
        f"Master/audio_in {k}" for k in (1, 2, 3)]
    assert all(c.get("value") == "1" for c in beat.iter("Controllable") if c.get("name") == "gaincontrol")
    assert {s.get("bypassed") for s in root.iter("PannerShell")} == {"1"}


def test_swap_in_audio_keeps_later_plugins_and_wiring(root):
    before = copy.deepcopy(sx.io(sx.route(root, "Beat"), "Output"))
    sx.swap_in_audio(root, "Beat", "frozen.wav", 0, 4 * SEC)
    beat = sx.route(root, "Beat")
    assert beat.get("default-type") == "audio" and beat.get("midi-playlist") is None
    assert [p.get("name") for p in beat.findall("Processor") if sx.is_plugin(p)] == ["Reverb"]
    assert ET.tostring(sx.io(beat, "Output")) == ET.tostring(before)
    region = sx.playlist(root, beat).find("Region")
    assert region.get("channels") == "3" and region.get("length") == f"a{4 * SEC}@a0"
    ids = {s.get("id"): s for s in root.find("Sources")}
    assert [ids[region.get(f"source-{k}")].get("channel") for k in range(3)] == ["0", "1", "2"]
    assert int(root.get("id-counter")) > max(int(i) for i in ids)


def test_sections_and_late_tracks(root):
    assert sx.sections(root) == [("Verse", 0, 2), ("Chorus", 2, 4)]
    assert sx.tracks_after(root, 4 * SEC) == ["Lead Gtr"]


def test_positions_stored_in_beats():
    in_beats = (SESSION.replace(f'end="a{4 * SEC}"', 'end="b11520"')
                .replace(f'start="a{2 * SEC}"', 'start="b7680"').replace(f"a{6 * SEC}@a0", "b3840@a0"))
    root = ET.fromstring(in_beats)
    assert sx.session_range(root) == (0, 4 * SEC)
    assert sx.sections(root) == [("Verse", 0, 2), ("Chorus", 2, 4)]
    assert sx.tracks_after(root, SEC // 4) == ["Lead Gtr", "Vox"] and sx.tracks_after(root, 4 * SEC) == []
    assert sx.plays(root, "Beat", int(1.9 * SEC), 3 * SEC) and not sx.plays(root, "Beat", 2 * SEC, 3 * SEC)
    with pytest.raises(ValueError, match="tempo"):
        sx.session_range(ET.fromstring(in_beats.replace(TEMPO, "<TempoMap/>")))


# ---- rendering ----


def test_render_makes_mix_and_groups_without_touching_the_session(project):
    before = {p: p.read_bytes() for p in project.rglob("*") if p.is_file()}
    done, jobs = run(project)
    assert sf.info(done.mix).duration == pytest.approx(4)
    assert set(done.stems) == set(done.groups) and len(jobs) == 2 + len(done.stems)
    assert any("end marker: Lead Gtr" in w for w in done.warnings)
    assert before == {p: p.read_bytes() for p in project.rglob("*") if p.is_file()}
    assert [p.name for p in (project.parent / "cache").iterdir()] == ["frozen"]
    assert (project.parent / "home/ardour9/recent").read_text() == "Song\n/song\n"


def test_instruments_are_frozen_again_only_when_they_change(project):
    assert run(project)[1][0].startswith("freeze-")
    session = project / "Song.ardour"
    session.write_text(SESSION.replace('value="0.5"', 'value="0.9"'))
    assert not any(j.startswith("freeze-") for j in run(project)[1])  # a fader moved
    (project / "interchange/Song/midifiles/beat.mid").write_bytes(b"other notes")
    assert run(project)[1][0].startswith("freeze-")
    (project / "plugins/77/state1/state.ttl").write_text("kit B")
    assert run(project)[1][0].startswith("freeze-")
    assert len(list((project.parent / "cache/frozen").iterdir())) == 1


def test_effects_before_the_instrument_and_automation_count_for_freezing(project):
    session = project / "Song.ardour"
    filt = '<Processor id="76" name="Velocity" type="lv2" active="{}" unique-id="v"/>'
    auto = '<Processor id="77" name="Sampler" type="lv2" active="1" unique-id="x"><Automation>{}</Automation>'
    old = '<Processor id="77" name="Sampler" type="lv2" active="1" unique-id="x">'
    frozen = lambda text: (session.write_text(text), run(project)[1][0].startswith("freeze-"))[1]  # noqa: E731
    assert frozen(SESSION)
    assert frozen(SESSION.replace(old, filt.format(1) + old)) and frozen(SESSION.replace(old, filt.format(0) + old))
    assert frozen(SESSION.replace(old, auto.format("<events>0 1</events>")))
    assert frozen(SESSION.replace(old, auto.format("<events>0 2</events>")))
    # Ardour renames the state folder on every save; that's no change.
    (project / "plugins/77/state1").rename(project / "plugins/77/state2")
    assert not frozen(SESSION.replace(old, auto.format("<events>0 2</events>")).replace('"state1"', '"state2"'))


def test_a_silent_freeze_is_tried_again(project, monkeypatch):
    monkeypatch.setenv("FAKE_SILENT", "freeze")
    done, jobs = run(project)
    assert jobs[0].startswith("freeze-") and any("rendered silent" in w for w in done.warnings)
    monkeypatch.delenv("FAKE_SILENT")
    done, jobs = run(project)
    assert jobs[0].startswith("freeze-") and not any("rendered silent" in w for w in done.warnings)
    assert not run(project)[1][0].startswith("freeze-")


def test_broken_links_dont_stop_a_render(project):
    (project / "plugins/77/state1/sample.wav").symlink_to("/gone/sample.wav")
    (project.parent / "home/ardour9/old").symlink_to("/gone/too")
    run(project)


def test_render_part_of_the_song(project):
    done, _ = run(project, span=(1, 2.5))
    assert sf.info(done.mix).duration == pytest.approx(1.5)
    assert done.start_seconds == 1
    assert done.resting == {"vocals"}  # its only region ends at 1 s
    with pytest.raises(rn.RenderError, match="outside"):
        run(project, span=(10, 12))


def test_crash_after_a_complete_file_is_fine_but_a_short_file_isnt(project, monkeypatch):
    monkeypatch.setenv("FAKE_EXIT", "139")
    run(project)
    monkeypatch.setenv("FAKE_SHORT", "1")
    with pytest.raises(rn.RenderError, match="failed"):
        run(project, span=(0, 2))


def test_solo_is_ignored_with_a_warning(project):
    session = project / "Song.ardour"
    session.write_text(SESSION.replace('id="501" value="0" self-solo="0"', 'id="501" value="1" self-solo="1"'))
    assert any("Solo was on for Vox" in w for w in run(project)[0].warnings)


def test_missing_tool(project, monkeypatch):
    monkeypatch.delenv(rn.ENV_EXPORT_TOOL)
    monkeypatch.setattr(rn.shutil, "which", lambda name: None)
    with pytest.raises(rn.RenderError, match="audio_file"):
        run(project)


def test_silent_detection(tmp_path):
    sf.write(tmp_path / "s.wav", np.zeros((48000, 2)), 48000)
    assert rn._is_silent(tmp_path / "s.wav")


def test_check_compares_with_the_mix_before_any_change(project, tmp_path):
    from ardour_drum_mcp.mixing.tools import _check

    session, state = project / "Song.ardour", tmp_path / "state"
    check = lambda: _check(session, state, None, None, "general", None, None, "song")  # noqa: E731
    first = check()
    assert "Sections (LUFS)" in first and "Since the last check" not in first
    assert "compare by ear" not in check()  # nothing was changed yet
    original = (state / "before-song.wav").read_bytes()
    (state / "changes.jsonl").write_text("[]\n")
    text = check()
    assert "no measurable change" in text and str(state / "listen-song-before.wav") in text
    assert (state / "before-song.wav").read_bytes() == original
    assert sf.info(state / "listen-song-after.wav").duration == pytest.approx(4)


def test_a_group_that_rests_in_the_checked_bars_is_no_fault(project, tmp_path, monkeypatch):
    from ardour_drum_mcp.mixing.tools import _check

    session = project / "Song.ardour"
    groups = {"vocals": ["Vox"], "guitars": ["Lead Gtr"], "drums": ["Beat"]}
    monkeypatch.setenv("FAKE_SILENT", "group-3")
    text = _check(session, tmp_path / "state", 2, 1, "general", None, groups, "bars-2-2")
    assert "vocals: doesn't play here" in text and "vocals is silent" not in text
    text = _check(session, tmp_path / "state", 1, 1, "general", None, groups, "bars-1-1")
    assert "vocals is silent" in text


def test_sections_outside_the_rendered_range(project):
    from ardour_drum_mcp.mixing.tools import _section_lines

    noise = np.random.default_rng(0).normal(0, 0.1, (48000 * 10, 2))
    done = rn.Render(None, {}, {}, 2.0, [("Count-in", 0, 1), ("Intro", 0, 5), ("Verse", 5, 40)])
    lines = _section_lines(done, noise, {}, 48000)
    assert len(lines) == 3 and "-70" not in "".join(lines) and "Intro: mix -1" in lines[1]


def test_bars_after_a_tempo_ramp(tmp_path):
    from ardour_drum_mcp.mixing.tools import _span

    session = tmp_path / "ramp.ardour"
    session.write_text(SESSION.replace('type="Constant"', 'type="Ramped"', 1))
    warnings = []
    assert _span(session, 2, 1, warnings) == (2, 6)  # from Ardour's own positions
    assert any("gradually" in w for w in warnings)


async def test_checks_take_turns(project, monkeypatch):
    import asyncio

    from mcp import Client

    from ardour_drum_mcp.mixing import tools
    from ardour_drum_mcp.server import build_server
    from test_mix_mixer import FakeArdour

    monkeypatch.setenv("XDG_CACHE_HOME", str(project.parent / "xdg"))
    monkeypatch.setattr(tools, "open_session_file", lambda snapshot=None: project / "Song.ardour")
    running, most, real = 0, 0, tools._check

    def check(*args):
        nonlocal running, most
        running += 1
        most = max(most, running)
        try:
            return real(*args)
        finally:
            running -= 1
    monkeypatch.setattr(tools, "_check", check)
    (project / "Older.ardour").write_text("<Session/>")
    async with Client(build_server(FakeArdour)) as c:
        results = await asyncio.gather(*(c.call_tool("check_mix", {}) for _ in range(3)))
    assert most == 1 and not any(r.is_error for r in results)
    assert "Song.ardour" in results[0].content[0].text and "1 other saved version" in results[0].content[0].text
