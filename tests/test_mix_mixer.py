"""Mixer changes against a small stand-in for Ardour's MCP server."""

import asyncio
import copy
import os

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


def comp():
    return {"name": "Comp", "enabled": True, "params": []}


class FakeArdour:
    """Keeps mixer state like Ardour does, including putting new plugins in the wrong place."""

    warnings: list[str] = []

    def __init__(self):
        self.saves = 0
        self.stuck = set()  # control ids that ignore writes
        self.lands_at = None  # where Ardour puts the next plugin, whatever was asked
        self.calls = 0
        self.fail = self.fail_after = lambda tool, n: None  # raise from here to lose the n-th call, or its answer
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

    @staticmethod
    def listed(chain):
        return [{"index": i, "name": p["name"], "enabled": p["enabled"], "preFader": not p.get("post")}
                for i, p in enumerate(chain)]

    async def call(self, tool, args=None):
        self.calls += 1
        self.fail(tool, self.calls)
        answer = await self.answer(tool, args)
        self.fail_after(tool, self.calls)
        return answer

    async def answer(self, tool, args):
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
                    "plugins": self.listed(chain)}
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
            before_fader = sum(not p.get("post") for p in chain)
            at = before_fader if self.lands_at is None else self.lands_at
            chain.insert(at, {**eq(), "enabled": a["enabled"]})
            return {"pluginIndex": at, "plugins": self.listed(chain)}
        elif tool == "plugin_reorder":
            sides = [p.get("post") for p in chain]  # Ardour keeps the fader where it is
            chain.insert(a["toIndex"], chain.pop(a["fromIndex"]))
            for p, side in zip(chain, sides):
                p.pop("post", None)
                p.update({"post": True} if side else {})
            return {"resolvedToIndex": a["toIndex"], "plugins": self.listed(chain)}
        elif tool == "plugin_set_position":
            moved = chain.pop(a["pluginIndex"])
            moved.pop("post", None)
            moved.update({"post": True} if a["postFader"] else {})
            at = len(chain) if a["postFader"] else sum(not p.get("post") for p in chain)
            chain.insert(at, moved)
            return {"resolvedPluginIndex": at, "plugins": self.listed(chain)}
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


def gains(a, track="2"):
    return [p["params"][1]["currentValue"] for p in a.tracks[track]["plugins"] if p["params"]]


def lost(*tools, after=0):
    """The connection drops when one of `tools` (or anything) is called, after `after` calls."""
    def fail(tool, n):
        if n > after and (not tools or tool in tools):
            raise ArdourError("Lost connection to Ardour")
    return fail


@pytest.mark.parametrize("position", [0, 1, 2, None])
async def test_adding_next_to_a_plugin_with_the_same_name_leaves_that_one_alone(tmp_path, position):
    a, log = FakeArdour(), tmp_path / "log"
    await mixer.apply(a, [change(plugin="ACE EQ", add=True, position=position, params={"Gain 1": -2})], log)
    where = 2 if position is None else position
    assert gains(a) == [*[1, 2][:where], -2, *[1, 2][where:]]
    await mixer.undo_last(a, log)
    assert gains(a) == [1, 2]


async def test_number_means_what_the_overview_showed_even_when_a_plugin_is_added_first(tmp_path):
    a, log = FakeArdour(), tmp_path / "log"
    await mixer.apply(a, [change(plugin="ACE EQ", add=True, position=0, params={"Gain 1": -2}),
                          change(plugin="ACE EQ", number=1, params={"Gain 1": 5})], log)
    assert gains(a) == [-2, 5, 2]
    await mixer.undo_last(a, log)
    assert gains(a) == [1, 2]


@pytest.mark.parametrize("lands_at", [0, 1, 2])
@pytest.mark.parametrize("position, place", [(0, 0), (1, 1), (2, 2), (None, 3), (9, 3)])
async def test_a_misplaced_plugin_is_moved_and_its_place_reported(tmp_path, position, place, lands_at):
    a, log = FakeArdour(), tmp_path / "log"
    others = [{"name": "Trim", "enabled": True, "params": []}, {"name": "Tube", "enabled": True, "params": []},
              {"name": "Comp", "enabled": True, "params": [], "post": True}]
    a.tracks["1"]["plugins"] = copy.deepcopy(others)
    a.lands_at = lands_at
    lines = await mixer.apply(a, [change("Master", plugin="ACE EQ", add=True, position=position)], log)
    chain = a.tracks["1"]["plugins"]
    assert [p["name"] for p in chain].index("ACE EQ") == place
    assert f"place {place + 1} of 4" in lines[0] and ("after the fader" in lines[0]) == (place == 3)
    assert [p for p in chain if p["name"] != "ACE EQ"] == others  # and none of them crossed the fader
    await mixer.undo_last(a, log)
    assert a.tracks["1"]["plugins"] == others


async def test_a_plugin_can_be_added_bypassed(tmp_path):
    a = FakeArdour()
    c = change("Master", plugin="ACE EQ", add=True, enabled=False)
    assert "bypassed" in (await mixer.preview(a, [c]))[0]
    await mixer.apply(a, [c], tmp_path / "log")
    assert a.tracks["1"]["plugins"][0]["enabled"] is False


async def test_a_plugin_is_removed_again_when_moving_it_fails(tmp_path):
    a = FakeArdour()
    a.tracks["2"]["plugins"].insert(0, comp())
    a.lands_at = 0
    start = copy.deepcopy(a.tracks)
    a.fail = lost("plugin_reorder", "plugin_set_position")
    with pytest.raises(ArdourError, match="put back"):
        await mixer.apply(a, [change(plugin="ACE EQ", add=True)], tmp_path / "log")
    assert a.tracks == start


async def test_a_lost_connection_during_apply_can_be_undone_later(tmp_path):
    changes = [change(fader_db=-9, pan=20), change(plugin="ACE EQ", params={"Gain 1": -5}),
               change(plugin="ACE EQ", add=True, position=0, params={"Gain 1": 3})]
    probe = FakeArdour()
    await mixer.apply(probe, changes, tmp_path / "probe")
    for n in range(probe.calls):
        a, log = FakeArdour(), tmp_path / f"log{n}"
        a.tracks["2"]["plugins"].insert(1, comp())
        start = copy.deepcopy(a.tracks)
        a.fail = lost(after=n)
        with pytest.raises(ArdourError):
            await mixer.apply(a, changes, log)
        a.fail = lambda tool, k: None
        if log.exists():
            await mixer.undo_last(a, log)
        assert a.tracks == start, f"connection lost after call {n}"
        assert not log.exists()


async def test_when_ardours_answer_is_lost_the_users_own_plugin_is_never_removed(tmp_path):
    add = [change(plugin="ACE EQ", add=True, position=0)]
    probe = FakeArdour()
    await mixer.apply(probe, add, tmp_path / "probe")
    for n, between in [(n, b) for n in range(probe.calls) for b in (True, False)]:
        a, log = FakeArdour(), tmp_path / f"log{n}{between}"
        if between:
            a.tracks["2"]["plugins"].insert(1, comp())
        a.fail, a.fail_after = lost(after=n + 1), lost(after=n)
        with pytest.raises(ArdourError):
            await mixer.apply(a, add, log)
        a.fail = a.fail_after = lambda tool, k: None
        left = await mixer.undo_last(a, log) if log.exists() else []
        assert [g for g in gains(a) if g] == [1, 2]
        assert gains(a) == [1, 2] or "Remove it by hand" in left[0]


async def test_a_cancelled_apply_can_be_undone(tmp_path):
    a, log = FakeArdour(), tmp_path / "log"
    start = copy.deepcopy(a.tracks)

    def cancel(tool, n):
        if tool == "track_set_pan":
            raise asyncio.CancelledError
    a.fail = cancel
    with pytest.raises(asyncio.CancelledError):
        await mixer.apply(a, [change(fader_db=-9, pan=20)], log)
    assert a.tracks["2"]["db"] == -9
    a.fail = lambda tool, n: None
    await mixer.undo_last(a, log)
    assert a.tracks == start


async def test_a_failed_undo_can_be_tried_again(tmp_path):
    changes = [change(fader_db=-9), change(plugin="ACE EQ", params={"Gain 1": -5}),
               change("Master", plugin="ACE EQ", add=True, params={"Gain 1": 3})]
    probe = FakeArdour()
    await mixer.apply(probe, changes, tmp_path / "probe")
    used = probe.calls
    await mixer.undo_last(probe, tmp_path / "probe")
    for n in range(probe.calls - used):
        a, log = FakeArdour(), tmp_path / f"log{n}"
        start = copy.deepcopy(a.tracks)
        await mixer.apply(a, changes, log)
        a.fail = lost(after=a.calls + n)
        with pytest.raises(ArdourError, match="run undo_mix again"):
            await mixer.undo_last(a, log)
        a.fail = lambda tool, k: None
        await mixer.undo_last(a, log)
        assert a.tracks == start, f"connection lost after call {n}"


async def test_undo_leaves_later_changes_by_the_user_alone(tmp_path):
    a, log = FakeArdour(), tmp_path / "log"
    await mixer.apply(a, [change(fader_db=-4, pan=20), change(plugin="ACE EQ", params={"Gain 1": -5})], log)
    a.tracks["2"]["db"] = -10
    text = "\n".join(await mixer.undo_last(a, log))
    assert a.tracks["2"]["db"] == -10 and a.tracks["2"]["pan"] == 0.5 and gains(a) == [1, 2]
    assert "left alone Vocals: fader" in text and "undid Vocals: fader" not in text


async def test_undo_keeps_an_added_plugin_that_the_user_adjusted_or_removed(tmp_path):
    for touch in ("adjust", "remove"):
        a, log = FakeArdour(), tmp_path / touch
        await mixer.apply(a, [change(plugin="ACE EQ", add=True, params={"Gain 1": -2})], log)
        if touch == "adjust":
            a.tracks["2"]["plugins"][2]["params"][1]["currentValue"] = -6
        else:
            a.tracks["2"]["plugins"].pop(2)
        left = gains(a)
        await mixer.undo_last(a, log)
        assert gains(a) == left


async def test_a_small_change_that_is_ignored_is_noticed(tmp_path):
    a = FakeArdour()
    a.tracks["2"]["plugins"] = [{"name": "Verb", "enabled": True, "params": [param(7, "Mix", 0.5, 0, 1, "%.2f")]}]
    await mixer.apply(a, [change(plugin="Verb", params={"Mix": 0.515})], tmp_path / "log")
    a.stuck = {7}
    with pytest.raises(ArdourError, match="didn't stick"):
        await mixer.apply(a, [change(plugin="Verb", params={"Mix": 0.53})], tmp_path / "log")


async def test_added_plugin_is_moved_to_the_requested_place(tmp_path):
    a = FakeArdour()
    a.lands_at = 1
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


async def test_writes_go_to_the_folder_ardour_has_open(song, tmp_path, monkeypatch):
    a = FakeArdour()
    assert not (await call(a, "mark_mix_copy", folder_name="Song copy"))[0]
    original = tmp_path / "Song"
    original.mkdir()
    (original / "Song.ardour").write_text("<Session/>")
    monkeypatch.setenv(open_session.ENV_SESSION_FILE, str(song / "Song.ardour"))
    changes = [{"track": "Vocals", "why": "quiet", "fader_db": -1}]
    monkeypatch.setattr(open_session, "_folders_in_use", lambda: {original})
    err, text = await call(a, "apply_mix", changes=changes, write=True)
    assert err and "ARDOUR_SESSION_FILE" in text and a.tracks["2"]["db"] == -3
    monkeypatch.setattr(open_session, "_folders_in_use", lambda: {original, song})
    assert (await call(a, "apply_mix", changes=changes, write=True))[0] and a.tracks["2"]["db"] == -3
    monkeypatch.setattr(open_session, "_folders_in_use", lambda: {song})
    assert not (await call(a, "apply_mix", changes=changes, write=True))[0] and a.tracks["2"]["db"] == -1


async def test_a_new_copy_with_the_same_name_starts_without_history(song):
    a = FakeArdour()
    await call(a, "mark_mix_copy", folder_name="Song copy")
    await call(a, "apply_mix", changes=[{"track": "Vocals", "why": "quiet", "fader_db": -1}], write=True)
    (song / open_session.COPY_MARK).unlink()  # deleted, and duplicated from the original again
    fresh = FakeArdour()
    fresh.tracks["2"]["db"] = -1
    await call(fresh, "mark_mix_copy", folder_name="Song copy")
    err, text = await call(fresh, "undo_mix")
    assert err and "no mix changes left" in text and fresh.tracks["2"]["db"] == -1


async def test_marking_twice_keeps_the_history(song):
    a = FakeArdour()
    for _ in range(2):
        await call(a, "mark_mix_copy", folder_name="Song copy")
        if a.tracks["2"]["db"] == -3:
            await call(a, "apply_mix", changes=[{"track": "Vocals", "why": "quiet", "fader_db": -1}], write=True)
    assert not (await call(a, "undo_mix"))[0] and a.tracks["2"]["db"] == -3


async def test_changes_that_could_not_be_saved_are_reported_as_made(song):
    a = FakeArdour()
    await call(a, "mark_mix_copy", folder_name="Song copy")
    a.fail = lost("session_save")
    err, text = await call(a, "apply_mix", changes=[{"track": "Vocals", "why": "quiet", "fader_db": -1}], write=True)
    assert err and "were made" in text and "not saved" in text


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
    (tmp_path / "proc/1/fd/4").touch()  # a file that was closed during the scan can't be read as a link
    assert open_session._folders_in_use(tmp_path / "proc") == {tmp_path / "Song copy"}


def test_open_session_file(song, tmp_path, monkeypatch):
    assert open_session.open_session_file() == song / "Song.ardour"
    (song / "v1.ardour").touch()
    os.utime(song / "v1.ardour", (1, 1))
    assert open_session.open_session_file() == song / "Song.ardour"
    assert open_session.open_session_file("v1") == open_session.open_session_file("v1.ardour") == song / "v1.ardour"
    with pytest.raises(ArdourError, match="There are: Song, v1"):
        open_session.open_session_file("../v1")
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

