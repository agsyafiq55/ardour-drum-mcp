"""Mixer changes against a small stand-in for Ardour's MCP server."""

import copy

import pytest
from mcp import Client

from ardour_drum_mcp.ardour.client import ArdourError
from ardour_drum_mcp.mixing import mixer, open_session
from ardour_drum_mcp.mixing.mixer import MixChange
from ardour_drum_mcp.mixing.tools import guide_topics, read_guide
from ardour_drum_mcp.server import build_server


def param(cid, label, value, lower, upper, fmt="%.1f dB", **more):
    return {"controlId": cid, "label": label, "currentValue": value, "lower": lower, "upper": upper, "printFmt": fmt,
            "isInput": True, "isControl": True, "isHidden": False, "scalePoints": [], **more}


def eq(gain=0.0):
    return {"name": "ACE EQ", "enabled": True, "params": [
        param(0, "Frequency 1", 160, 20, 20000, "%.0f Hz"), param(1, "Gain 1", gain, -20, 20),
        param(2, "Output Level", 0, -60, 10, isInput=False)]}


class FakeArdour:
    """Keeps mixer state like Ardour does, including putting new plugins in the wrong place."""

    warnings: list[str] = []

    def __init__(self):
        self.saves = 0
        self.stuck = set()  # control ids that ignore writes
        self.tracks = {
            "1": {"name": "Master", "type": "bus", "db": 0.0, "pan": 0.5, "mute": False, "sends": [], "plugins": []},
            "2": {"name": "Vocals", "type": "audio_track", "db": -3.0, "pan": 0.5, "mute": False,
                  "sends": [{"to": "Plate", "db": -12.0}], "plugins": [eq(1), eq(2)]},
            "3": {"name": "Plate", "type": "bus", "db": 0.0, "pan": 0.75, "mute": False, "sends": [], "plugins": []},
        }

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        pass

    async def call(self, tool, args=None):
        a = args or {}
        if tool == "tracks_list":
            return {"tracks": [{"id": i, "name": t["name"], "type": t["type"]} for i, t in self.tracks.items()]}
        if tool == "session_save":
            assert not a  # a named snapshot would copy every MIDI file in the session
            self.saves += 1
            return {"saved": True}
        if tool == "plugin_list_available":
            return {"plugins": [
                {"name": "ACE EQ", "pluginId": "vst:eq", "type": "lxvst", "typeLabel": "VST2"},
                {"name": "ACE EQ", "pluginId": "lv2:eq", "type": "lv2", "typeLabel": "LV2"},
                {"name": "ACE EQ Pro", "pluginId": "lv2:pro", "type": "lv2", "typeLabel": "LV2"}]}
        t = self.tracks[a["id"]]
        chain = t["plugins"]
        if tool == "track_get_info":
            return {"name": t["name"], "fader": {"db": t["db"]}, "pan": {"position": t["pan"]}, "mute": t["mute"],
                    "solo": False,
                    "sends": [{"index": i, "name": s["to"], "active": True, "db": s["db"], "targetRouteName": s["to"]}
                              for i, s in enumerate(t["sends"])],
                    "plugins": [{"index": i, "name": p["name"], "enabled": p["enabled"]} for i, p in enumerate(chain)]}
        if tool == "plugin_get_description":
            return {"parameters": copy.deepcopy(chain[a["pluginIndex"]]["params"])}
        if tool == "track_set_fader_db":
            t["db"] = a["db"]
        elif tool == "track_set_pan":
            t["pan"] = a["position"]
        elif tool == "track_set_mute":
            t["mute"] = a["value"]
        elif tool == "track_set_send_level_db":
            t["sends"][a["sendIndex"]]["db"] = a["db"]
        elif tool == "plugin_set_enabled":
            chain[a["pluginIndex"]]["enabled"] = a["enabled"]
        elif tool == "plugin_set_parameter_by_control_value":
            if a["controlId"] not in self.stuck:
                next(p for p in chain[a["pluginIndex"]]["params"] if p["controlId"] == a["controlId"])[
                    "currentValue"] = a["value"]
        elif tool == "plugin_add_by_plugin_id":
            assert a["pluginId"] == "lv2:eq"  # real units beat the VST version
            chain.append(eq())
        elif tool == "plugin_reorder":
            chain.insert(a["toIndex"], chain.pop(a["fromIndex"]))
        elif tool == "plugin_remove":
            chain.pop(a["pluginIndex"])
        else:
            raise AssertionError(tool)
        return {}


def change(track="Vocals", **kw):
    return MixChange(track=track, why="test", **kw)


async def test_overview_shows_values_with_units_and_hides_meters():
    text = await mixer.overview(FakeArdour())
    assert "Vocals (audio track): fader -3.0 dB" in text
    assert "send to Plate: -12.0 dB" in text
    assert "Frequency 1 160 Hz, Gain 1 2 dB" in text
    assert "Output Level" not in text
    assert "Plate (bus): fader 0.0 dB, pan -50" in text  # Ardour's 0.75 is half left
    one = await mixer.overview(FakeArdour(), "Vocals")
    assert "Gain 1 = 1 dB  [-20 to 20]" in one and "Master" not in one


async def test_apply_and_undo_round_trip(tmp_path):
    a, log = FakeArdour(), tmp_path / "log.jsonl"
    start = copy.deepcopy(a.tracks)
    await mixer.apply(a, [
        change(fader_db=-1.5, pan=-50, mute=True, send_to="Plate", send_db=-9),
        change(plugin="ACE EQ", number=2, params={"gain 1": -3}, enabled=False),
        change("Master", plugin="ACE EQ", add=True, params={"Gain 1": 1}),
    ], log)
    v = a.tracks["2"]
    assert (v["db"], v["pan"], v["mute"], v["sends"][0]["db"]) == (-1.5, 0.75, True, -9)
    assert v["plugins"][0] == eq(1) and v["plugins"][1]["enabled"] is False
    assert v["plugins"][1]["params"][1]["currentValue"] == -3
    assert a.tracks["1"]["plugins"][0]["params"][1]["currentValue"] == 1
    await mixer.undo_last(a, log)
    assert a.tracks == start
    with pytest.raises(ArdourError, match="no mix changes left"):
        await mixer.undo_last(a, log)


async def test_undo_goes_back_one_batch_at_a_time(tmp_path):
    a, log = FakeArdour(), tmp_path / "log.jsonl"
    await mixer.apply(a, [change(fader_db=-4)], log)
    await mixer.apply(a, [change(fader_db=-5)], log)
    await mixer.undo_last(a, log)
    assert a.tracks["2"]["db"] == -4
    await mixer.undo_last(a, log)
    assert a.tracks["2"]["db"] == -3


async def test_added_plugin_is_moved_to_the_requested_place(tmp_path):
    a = FakeArdour()
    a.tracks["2"]["plugins"] = [{"name": "Comp", "enabled": True, "params": []}]
    await mixer.apply(a, [change(plugin="ACE EQ", add=True, position=0, params={"Gain 1": -2})], tmp_path / "log")
    assert [p["name"] for p in a.tracks["2"]["plugins"]] == ["ACE EQ", "Comp"]
    assert a.tracks["2"]["plugins"][0]["params"][1]["currentValue"] == -2


@pytest.mark.parametrize("bad, message", [
    (dict(track="Vox", fader_db=0), "No track or bus called 'Vox'"),
    (dict(fader_db=9), "must be"),
    (dict(plugin="Reverb", params={"Size": 1}), "It has: ACE EQ"),
    (dict(plugin="ACE EQ", params={"Gain 9": 1}), "It has: Frequency 1, Gain 1"),
    (dict(plugin="ACE EQ", params={"Gain 1": 40}), "must be -20 to 20"),
    (dict(plugin="ACE", add=True), "No plugin called exactly 'ACE'"),
    (dict(params={"Gain 1": 1}), "Name the plugin"),
    (dict(send_to="Master", send_db=0), "no send to 'Master'"),
    (dict(), "doesn't change anything"),
])
async def test_bad_changes_are_refused_before_anything_is_written(tmp_path, bad, message):
    a = FakeArdour()
    start = copy.deepcopy(a.tracks)
    with pytest.raises(ArdourError, match=message):
        await mixer.apply(a, [change(fader_db=-9), MixChange(**{"track": "Vocals", "why": "x", **bad})], tmp_path / "log")
    assert a.tracks == start and not (tmp_path / "log").exists()


@pytest.mark.parametrize("last", [
    dict(plugin="ACE EQ", params={"Gain 1": -5}),  # Ardour ignores the write
    dict(plugin="ACE EQ", add=True, params={"Gain 9": 1}),  # wrong label, only known after adding
])
async def test_a_failing_batch_is_put_back(tmp_path, last):
    a = FakeArdour()
    a.stuck = {1}
    start = copy.deepcopy(a.tracks)
    with pytest.raises(ArdourError, match="put back"):
        await mixer.apply(a, [change(fader_db=-9), change(**last)], tmp_path / "log")
    assert a.tracks == start and not (tmp_path / "log").exists()


# ---- through the MCP server ----


@pytest.fixture
def song(tmp_path, monkeypatch):
    folder = tmp_path / "Song copy"
    folder.mkdir()
    (folder / "Song.ardour").write_text("""<Session><Routes><Route name="Vocals"><Processor type="amp">
        <Controllable name="gaincontrol" value="0.7079"/></Processor></Route></Routes></Session>""")
    monkeypatch.delenv(open_session.ENV_SESSION_FILE, raising=False)
    monkeypatch.setattr(open_session, "_folders_in_use", lambda: {folder})
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return folder


async def call(ardour, tool, **args):
    async with Client(build_server(lambda: ardour)) as c:
        r = await c.call_tool(tool, args)
        return r.is_error, r.content[0].text


async def test_writes_need_a_marked_copy(song):
    a = FakeArdour()
    changes = [{"track": "Vocals", "why": "quiet", "fader_db": -1}]
    err, text = await call(a, "apply_mix", changes=changes)
    assert not err and "fader -3.0 -> -1.0 dB" in text and a.tracks["2"]["db"] == -3
    err, text = await call(a, "apply_mix", changes=changes, write=True)
    assert err and "isn't marked as a copy" in text and a.tracks["2"]["db"] == -3
    err, _ = await call(a, "mark_mix_copy", folder_name="Song")
    assert err
    assert not (await call(a, "mark_mix_copy", folder_name="Song copy"))[0]
    assert not (await call(a, "apply_mix", changes=changes, write=True))[0] and a.tracks["2"]["db"] == -1
    assert not (await call(a, "undo_mix"))[0] and a.tracks["2"]["db"] == -3
    assert a.saves == 2 and sorted(p.name for p in song.iterdir()) == ["Song.ardour", open_session.COPY_MARK]


async def test_unsaved_faders(song):
    a = FakeArdour()
    assert await open_session.unsaved_faders(a, song / "Song.ardour") == []
    a.tracks["2"]["db"] = -6
    assert await open_session.unsaved_faders(a, song / "Song.ardour") == ["Vocals"]


def test_open_folder_comes_from_ardours_open_files(tmp_path):
    for name in ("Song", "Song copy", "Other"):
        (tmp_path / name / "interchange").mkdir(parents=True)
        (tmp_path / name / "x.ardour").touch()
    for pid, exe, name in ((1, "ardour-9.8", "Song copy"), (2, "ardour9-export", "Song"), (3, "player", "Other")):
        (tmp_path / f"proc/{pid}/fd").mkdir(parents=True)
        (tmp_path / f"proc/{pid}/exe").symlink_to(f"/usr/lib/{exe}")
        (tmp_path / f"proc/{pid}/fd/5").symlink_to(tmp_path / name / "interchange/s/audiofiles/a.wav")
    assert open_session._folders_in_use(tmp_path / "proc") == {tmp_path / "Song copy"}


def test_open_session_file(song, tmp_path, monkeypatch):
    assert open_session.open_session_file() == song / "Song.ardour"
    monkeypatch.setattr(open_session, "_folders_in_use", lambda: {song, tmp_path})
    with pytest.raises(ArdourError, match="More than one session"):
        open_session.open_session_file()
    monkeypatch.setattr(open_session, "_folders_in_use", set)
    monkeypatch.setattr(open_session, "default_config_dirs", lambda: [tmp_path])
    with pytest.raises(ArdourError, match="ARDOUR_SESSION_FILE"):
        open_session.open_session_file()
    (tmp_path / "recent").write_text(f"Song\n{song}\nSong\n{tmp_path}\n")
    assert open_session.open_session_file() == song / "Song.ardour"


async def test_check_mix_measures_a_file(tmp_path):
    import numpy as np
    import soundfile as sf

    x = 1.5 * np.sin(np.arange(48000 * 4) * 0.13)
    sf.write(tmp_path / "loud.wav", np.stack([x, x], 1), 48000, subtype="FLOAT")
    err, text = await call(FakeArdour(), "check_mix", audio_file=str(tmp_path / "loud.wav"))
    assert not err and "1. The mix clips" in text
    err, text = await call(FakeArdour(), "check_mix", audio_file=str(tmp_path / "missing.wav"))
    assert err and "Can't read" in text


async def test_guides(song):
    err, text = await call(FakeArdour(), "mixing_guide")
    assert not err and "check_mix" in text
    err, text = await call(FakeArdour(), "mixing_guide", topic="nope")
    assert err and "master-bus" in text


def test_start_guide_lists_every_topic():
    start = read_guide("start")
    assert [t for t in guide_topics() if t != "start" and f"`{t}`" not in start] == []

