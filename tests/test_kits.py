from pathlib import Path

import pytest

from ardour_drum_mcp.kits.loader import (
    KitMap,
    available_kits,
    kit_from_drumgizmo_midimap,
    load_kit,
)
from ardour_drum_mcp.models import LANES

FIXTURES = Path(__file__).parent / "fixtures"


def test_shipped_kits_cover_every_lane():
    assert {"gm", "muldjord"} <= set(available_kits())
    for name in ("gm", "muldjord"):
        kit = load_kit(name)
        assert kit.name == name
        assert set(kit.notes) == set(LANES)


def test_gm_kit_values():
    kit = load_kit("gm")
    assert kit.notes["K"] == [36]
    assert kit.notes["X"] == [52]
    assert kit.lane_for(38) == "S"
    assert kit.lane_for(99) is None


def test_default_kit_is_muldjord(monkeypatch):
    monkeypatch.delenv("DRUM_KIT", raising=False)
    assert load_kit().name == "muldjord"
    assert load_kit().notes["K"] == [36, 35]


def test_drum_kit_env_var(monkeypatch):
    monkeypatch.setenv("DRUM_KIT", "gm")
    assert load_kit().name == "gm"


def test_load_toml_path(tmp_path):
    path = tmp_path / "mykit.toml"
    path.write_text('name = "mine"\n[notes]\nK = [35, 36]\nS = [40]\n')
    kit = load_kit(str(path))
    assert kit == KitMap("mine", {"K": [35, 36], "S": [40]})


def test_bad_toml_lane(tmp_path):
    path = tmp_path / "bad.toml"
    path.write_text('[notes]\nZ = [1]\n')
    with pytest.raises(ValueError):
        load_kit(str(path))


def test_unknown_kit_name():
    with pytest.raises(ValueError, match="unknown kit"):
        load_kit("nope")


def test_pitch_for_cycles():
    kit = KitMap("t", {"K": [36, 35], "S": [38]})
    assert [kit.pitch_for("K", i) for i in range(4)] == [36, 35, 36, 35]
    assert kit.pitch_for("S", 5) == 38
    assert kit.pitch_for("X", 0) is None


def test_drumgizmo_midimap():
    kit = kit_from_drumgizmo_midimap(FIXTURES / "drumgizmo_midimap.xml")
    assert kit.name == "drumgizmo_midimap"
    assert kit.notes == {
        "K": [35, 36],
        "S": [38],
        "H": [42],
        "O": [46],
        "P": [44],
        "C": [49],
        "C2": [57],
        "R": [51],
        "B": [53],
        "X": [54],
        "T1": [48],
        "T2": [47],
        "F1": [43],
        "F2": [41],
    }


def test_load_kit_xml_path():
    kit = load_kit(str(FIXTURES / "drumgizmo_midimap.xml"))
    assert kit.lane_for(57) == "C2"
    assert kit.lane_for(37) is None  # SnareRest is ignored


def test_muldjord_kit_matches_muldjordkit3_midimap():
    kit = load_kit("muldjord")
    # China is 52 and the lowest rack tom (Tom3) is 45 in MuldjordKit3's Midimap.xml.
    assert kit.notes["X"] == [52]
    assert kit.notes["F1"] == [45]
    assert kit.notes["F2"] == [41]
