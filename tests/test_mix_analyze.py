"""Generated sounds with known answers."""

import numpy as np
import pytest

from ardour_drum_mcp.mixing import analyze, report

RATE = 48000


def tone(freq: float, level_db: float, seconds: float = 6, right: float = 1.0) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    left = 10 ** (level_db / 20) * np.sin(2 * np.pi * freq * t)
    return np.stack([left, left * right], axis=1)


def noise(level: float, seed: int, seconds: float = 6) -> np.ndarray:
    return np.random.default_rng(seed).normal(0, level, (int(seconds * RATE), 2))


def problems(mix, groups=None, stands_out=None, clashes=(), style="general", reference=None) -> str:
    found = report.find_problems(mix, groups or {}, stands_out or {}, list(clashes), style, reference)
    return "\n".join(p.text for p in found)


def test_loudness_and_peak_of_a_known_tone():
    m = analyze.measure(tone(997, -20), RATE)
    assert m.lufs == pytest.approx(-20, abs=0.1)  # BS.1770: 997 Hz in both channels reads its peak level
    assert m.true_peak == pytest.approx(-20, abs=0.1)
    assert m.swing == pytest.approx(0, abs=0.1)
    assert m.clipped == 0


def test_true_peak_ignores_block_edges():
    # Longer than one block, and cut where the wave is at its top.
    assert analyze.true_peak(tone(997, -20, seconds=12), RATE) == pytest.approx(-20, abs=0.05)


def test_true_peak_sees_between_samples():
    t = np.arange(RATE * 2)
    x = np.sin(np.pi / 2 * t + np.pi / 4)  # samples only ever reach 0.707
    assert np.abs(x).max() < 0.71
    assert analyze.true_peak(np.stack([x, x], axis=1), RATE) == pytest.approx(0, abs=0.3)


def test_clipped_tone_is_the_first_problem():
    m = analyze.measure(tone(200, 2), RATE)
    assert m.clipped > 0
    assert problems(m).startswith("The mix clips")


def test_energy_lands_in_the_right_band():
    for freq, band in ((40, "sub"), (90, "bass"), (250, "low mids"), (1000, "mids"), (3000, "presence"), (9000, "air")):
        m = analyze.measure(tone(freq, -12), RATE)
        assert max(m.bands, key=m.bands.get) == band


def test_opposite_polarity_vanishes_in_mono():
    m = analyze.measure(tone(300, -12, right=-1), RATE)
    assert m.mono_loss < -40
    assert "in mono" in problems(m, {"guitars": m})


def test_same_and_unrelated_sides():
    assert analyze.measure(tone(80, -12), RATE).low_match == pytest.approx(1, abs=0.01)
    wide = analyze.measure(noise(0.1, 1), RATE)
    assert wide.mono_loss == pytest.approx(-3, abs=0.3)
    assert "in mono" not in problems(wide, {"guitars": wide})  # hard-panned doubles are normal


def test_silence():
    assert analyze.measure(np.zeros((RATE * 3, 2)), RATE) is None
    ok = analyze.measure(tone(997, -14), RATE)
    assert "drums is silent" in problems(ok, {"drums": None})


def test_two_tones_in_one_band_clash_and_apart_they_dont():
    a, b = (tone(250, -12), RATE), (tone(300, -10), RATE)
    _, clashes = analyze.compare_groups({"guitars": a, "bass": b})
    assert [(c.a, c.b, c.band) for c in clashes] == [("bass", "guitars", "low mids")]  # louder first
    assert clashes[0].share > 0.95 and clashes[0].gap == pytest.approx(2, abs=0.1)
    text = problems(analyze.measure(*a), clashes=clashes)
    assert "To make bass clear, cut guitars there by 2-3 dB." in text
    text = problems(analyze.measure(*a), clashes=[analyze.Clash("guitars", "vocals", "mids", 0.5, 2.0)])
    assert "To make vocals clear, cut guitars there by about 5 dB, or cut less and raise vocals." in text
    _, clashes = analyze.compare_groups({"guitars": a, "vocals": (tone(3000, -12), RATE)})
    assert clashes == []


def test_buried_group():
    parts = {"guitars": (noise(0.2, 1), RATE), "vocals": (noise(0.02, 2), RATE)}
    stands_out, _ = analyze.compare_groups(parts)
    assert stands_out["vocals"] == pytest.approx(-20, abs=4)
    assert stands_out["guitars"] == pytest.approx(20, abs=4)
    assert "vocals is hard to hear" in problems(analyze.measure(*parts["guitars"]), stands_out=stands_out)


def test_reference_sets_the_target():
    mix, ref = analyze.measure(noise(0.05, 1), RATE), analyze.measure(tone(80, -8), RATE)
    text = problems(mix, reference=ref)
    assert "Bass (60 Hz-120 Hz)" in text and "less than the reference" in text
    same = problems(mix, reference=mix)
    assert "reference" not in same and "target" not in same


def test_change_lines_only_report_real_moves():
    m = analyze.measure(tone(997, -20), RATE).as_dict()
    old = {"mix": m, "groups": {"bass": -20.0}, "stands_out": {}, "problems": 3}
    new = {"mix": {**m, "lufs": -18.0}, "groups": {"bass": -20.1}, "stands_out": {}, "problems": 2}
    text = "\n".join(report.change_lines(old, new))
    assert "3 -> 2" in text and "-20.0 -> -18.0" in text and "bass level" not in text


def test_change_lines_follow_clashes_even_when_the_louder_side_flips():
    m = analyze.measure(tone(997, -20), RATE).as_dict()
    base = {"mix": m, "groups": {}, "stands_out": {}, "problems": 1}
    old = {**base, "clashes": [["drums", "bass", "low mids", 0.54, 1.0], ["guitars", "vocals", "mids", 0.6, 1.0]]}
    new = {**base, "clashes": [["bass", "drums", "low mids", 0.41, 1.0]]}
    text = "\n".join(report.change_lines(old, new))
    assert "bass and drums fight in the low mids: 54% -> 41%" in text
    assert "guitars and vocals fight in the mids: 60% -> under 35%" in text
