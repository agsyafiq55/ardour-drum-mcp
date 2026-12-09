import random
from pathlib import Path

import pytest

from ardour_drum_mcp.engine.grid import format_grid, parse_grid
from ardour_drum_mcp.models import TimeSig
from ardour_drum_mcp.patterns.library import BUILTIN_DIR, PatternLibrary

GOOD = """\
id: {id}
style: {style}
bpm: {bpm}
K: x...x...x...x...
S: ....x.......x...
"""


@pytest.fixture
def lib():
    return PatternLibrary(dirs=[])


def write(path: Path, id="my_beat", style="user_style", bpm="100-140"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(GOOD.format(id=id, style=style, bpm=bpm))
    return path


def test_every_builtin_parses_and_round_trips():
    files = sorted(BUILTIN_DIR.glob("*.txt"))
    assert len(files) >= 15
    for path in files:
        grid = parse_grid(path.read_text())
        assert grid.id == path.stem
        assert grid.bpm_min is not None and grid.description and grid.tags
        assert parse_grid(format_grid(grid)) == grid


def test_builtins_load_without_errors(lib):
    assert lib.errors == []
    assert len(lib) >= 15


def test_fills(lib):
    fills = lib.list(kind="fill")
    assert len(fills) >= 4
    for f in fills:
        assert f.style == "fill" and f.bars == 1
        assert "C" not in f.lanes and "C2" not in f.lanes  # next bar's crash lands the fill


def test_style_filter(lib):
    blasts = lib.list(style="traditional_blast")
    assert blasts and all(g.style == "traditional_blast" for g in blasts)
    assert {"trad_blast_ride", "trad_blast_crash"} <= {g.id for g in blasts}


def test_bpm_filter(lib):
    slow = lib.list(bpm=70)
    assert slow and all(g.bpm_min <= 70 <= g.bpm_max for g in slow)
    assert "half_time" in {g.id for g in slow}
    assert "hammer_blast" not in {g.id for g in slow}


def test_kind_filter_and_sorting(lib):
    grooves = lib.list(kind="groove")
    assert grooves and all(g.kind == "groove" for g in grooves)
    everything = lib.list()
    assert everything == sorted(everything, key=lambda g: (g.kind, g.style, g.id))


def test_get_unknown_id_suggests(lib):
    assert lib.get("polka").id == "polka"
    with pytest.raises(KeyError, match="trad_blast_ride"):
        lib.get("trad_blast_rid")


def test_pick_prefers_bpm_match(lib):
    assert lib.pick("double_bass", bpm=120).id == "double_bass_16ths"
    assert lib.pick("double_bass", bpm=105).id == "double_bass_triplets"
    # Out of every range: closest range wins.
    assert lib.pick("half_time", bpm=150, time_sig="4/4").id == "half_time"
    picked = lib.pick("traditional_blast", bpm=200, rng=random.Random(1))
    assert picked.style == "traditional_blast"
    assert lib.pick("fill", bpm=220, kind="fill").kind == "fill"


def test_pick_unknown_style_lists_styles(lib):
    with pytest.raises(KeyError, match="hammer_blast"):
        lib.pick("jazz_waltz")


def test_styles(lib):
    styles = lib.styles()
    for s in ("traditional_blast", "hammer_blast", "bomb_blast", "skank_beat", "gravity_blast",
              "d_beat", "polka", "double_bass", "half_time", "fill"):
        assert s in styles


def test_summary_line(lib):
    line = lib.summary_line(lib.get("trad_blast_ride"))
    assert line.startswith("trad_blast_ride  traditional_blast  160-240bpm  1 bar  - ")


def test_user_dir_loading(tmp_path):
    write(tmp_path / "nested" / "deep" / "my_beat.txt")
    lib = PatternLibrary(dirs=[tmp_path])
    grid = lib.get("my_beat")
    assert grid.source == str(tmp_path)
    assert "user_style" in lib.styles()
    assert lib.errors == []


def test_env_var_dirs(tmp_path, monkeypatch):
    write(tmp_path / "a" / "env_beat.txt", id="env_beat")
    monkeypatch.setenv("PATTERN_DIRS", str(tmp_path / "a"))
    monkeypatch.chdir(tmp_path)  # no patterns/user here
    assert "env_beat" in PatternLibrary()


def test_id_clash_gets_folder_prefix(tmp_path):
    write(tmp_path / "pack1" / "polka.txt", id="polka", style="polka")
    write(tmp_path / "pack2" / "polka.txt", id="polka", style="polka")
    lib = PatternLibrary(dirs=[tmp_path])
    assert lib.get("polka").source == "builtin"
    assert lib.get("pack1_polka").source == str(tmp_path)
    assert lib.get("pack2_polka").source == str(tmp_path)


def test_broken_file_goes_to_errors(tmp_path):
    write(tmp_path / "good.txt", id="good_one")
    (tmp_path / "broken.txt").write_text("id: broken\nstyle: x\nK: x.x\n")
    (tmp_path / "garbage.txt").write_text("this is not a grid")
    lib = PatternLibrary(dirs=[tmp_path, tmp_path / "missing"])
    assert "good_one" in lib
    assert "broken" not in lib
    assert len(lib.errors) == 3
    assert any("broken.txt" in e for e in lib.errors)
    assert any("not found" in e for e in lib.errors)


def test_midi_file_never_crashes(tmp_path):
    # Works whether or not engine.midi_import exists yet: either loads or lands in errors.
    (tmp_path / "junk.mid").write_bytes(b"not really midi")
    lib = PatternLibrary(dirs=[tmp_path])
    assert len(lib.errors) == 1


# ---- time signatures ----

def test_34_builtins_parse():
    files = sorted(BUILTIN_DIR.glob("*_34.txt"))
    assert len(files) >= 10
    for path in files:
        grid = parse_grid(path.read_text())
        assert grid.time_sig == TimeSig(3, 4)
        assert all(len(cells) == grid.steps_per_beat * 3 * grid.bars for cells in grid.lanes.values())


def test_34_covers_required_styles(lib):
    styles = lib.styles(time_sig="3/4")
    for s in ("traditional_blast", "hammer_blast", "bomb_blast", "skank_beat",
              "double_bass", "half_time", "fill"):
        assert s in styles
    assert any(g.bars == 2 for g in lib.list(time_sig="3/4", kind="groove"))
    assert len(lib.list(time_sig="3/4", kind="fill")) >= 2


def test_meters(lib):
    assert lib.meters() == ["3/4", "4/4", "6/8"]


def test_list_time_sig_filter(lib):
    three = lib.list(time_sig="3/4")
    four = lib.list(time_sig=TimeSig(4, 4))
    assert three and all(g.time_sig == TimeSig(3, 4) for g in three)
    assert four and all(g.time_sig == TimeSig(4, 4) for g in four)
    six = lib.list(time_sig="6/8")
    assert six and all(g.time_sig == TimeSig(6, 8) for g in six)
    assert len(three) + len(four) + len(six) == len(lib)
    with pytest.raises(ValueError):
        lib.list(time_sig="three")


def test_pick_time_sig(lib):
    assert lib.pick("traditional_blast", bpm=200, time_sig="3/4").time_sig == TimeSig(3, 4)
    assert lib.pick("traditional_blast", bpm=200, time_sig="4/4").time_sig == TimeSig(4, 4)
    assert lib.pick("half_time", bpm=80, time_sig="3/4").id == "waltz_half_time_34"


def test_pick_fill_in_34(lib):
    fill = lib.pick("fill", bpm=200, kind="fill", time_sig="3/4")
    assert fill.kind == "fill" and fill.time_sig == TimeSig(3, 4)


def test_pick_style_missing_in_meter(lib):
    # gravity_blast and d_beat only exist in 4/4.
    with pytest.raises(KeyError, match="skank_beat"):
        lib.pick("gravity_blast", time_sig="3/4")
    with pytest.raises(KeyError, match="Meters available"):
        lib.pick("d_beat", time_sig="7/8")


def test_summary_line_shows_meter(lib):
    assert "  3/4  - " in lib.summary_line(lib.get("trad_blast_ride_34"))
