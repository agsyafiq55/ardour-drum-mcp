import random

import mido
import pytest

from ardour_drum_mcp.engine.grid import parse_grid
from ardour_drum_mcp.engine.midi_import import midi_to_grid
from ardour_drum_mcp.engine.render import missing_lanes, render_grid, render_sections
from ardour_drum_mcp.kits.loader import KitMap, load_kit
from ardour_drum_mcp.models import Grid, SectionRequest, TimeSig

KIT = KitMap("test", {"K": [36, 35], "S": [38], "C": [49], "H": [42]})

BLAST = parse_grid(
    """
id: blast
style: traditional_blast
K: x.x.x.x.x.x.x.x.
S: .x.x.x.x.x.x.x.x
"""
)

FILL = parse_grid(
    """
id: fill
style: fill
kind: fill
S: xxxxxxxxxxxxxxxx
"""
)


def starts(notes, pitch):
    return [n.start_beats for n in notes if n.pitch == pitch]


def test_16th_timing():
    notes = render_grid(BLAST, KIT)
    assert starts(notes, 38)[0] == 0.25
    assert notes[0].start_beats == 0.0
    assert all(n.length_beats == 0.25 for n in notes)
    assert len(notes) == 16


def test_32nd_timing():
    grid = Grid("g", "s", {"S": ".x" + "." * 30}, steps_per_beat=8)
    notes = render_grid(grid, KIT)
    assert notes[0].start_beats == 0.125
    assert notes[0].length_beats == 0.125


def test_kick_alternates_across_bars():
    notes = render_grid(BLAST, KIT, bars=2)
    kicks = [n.pitch for n in notes if n.pitch in (35, 36)]
    assert len(kicks) == 16
    assert kicks == [36, 35] * 8


def test_velocity_from_cells():
    grid = Grid("g", "s", {"S": "xXg." + "." * 12})
    assert [n.velocity for n in render_grid(grid, KIT)] == [100, 124, 50]


def test_tiling_two_bar_grid_over_three_bars():
    grid = Grid("g", "s", {"S": "x" + "." * 15 + ".x" + "." * 14}, bars=2)
    notes = render_grid(grid, KIT, bars=3, start_beats=4.0)
    assert starts(notes, 38) == [4.0, 8.25, 12.0]


def test_missing_lanes_skipped():
    grid = Grid("g", "s", {"S": "x" + "." * 15, "X": "x" + "." * 15, "R": "." * 16})
    assert missing_lanes(grid, KIT) == ["X"]  # R has no hits, so it doesn't matter
    assert [n.pitch for n in render_grid(grid, KIT)] == [38]


def test_humanize_is_deterministic_and_clamped():
    a = render_grid(BLAST, KIT, rng=random.Random(1), humanize=10)
    b = render_grid(BLAST, KIT, rng=random.Random(1), humanize=10)
    assert a == b
    assert any(n.velocity != 100 for n in a)
    loud = Grid("g", "s", {"S": "X" * 16})
    assert all(1 <= n.velocity <= 127 for n in render_grid(loud, KIT, rng=random.Random(0), humanize=50))


def _render(requests, **kw):
    return render_sections(
        requests,
        resolve_groove=lambda r: BLAST,
        resolve_fill=lambda r: FILL,
        kit=KIT,
        time_sig=TimeSig(4, 4),
        **kw,
    )


def test_section_offset():
    notes = _render([SectionRequest(start_bar=5, bars=2, crash_first=False)])
    assert notes[0].start_beats == 16.0
    assert notes[-1].start_beats == 16.0 + 8 - 0.25


def test_section_offset_three_four():
    notes = render_sections(
        [SectionRequest(start_bar=3, bars=1, crash_first=False)],
        resolve_groove=lambda r: Grid("g", "s", {"S": "x" + "." * 11}, time_sig=TimeSig(3, 4)),
        resolve_fill=lambda r: None,
        kit=KIT,
        time_sig=TimeSig(3, 4),
    )
    assert notes[0].start_beats == 6.0


def test_fill_replaces_last_bar():
    notes = _render([SectionRequest(start_bar=1, bars=2, crash_first=False, fill_last_bar=True)])
    bar2 = [n for n in notes if n.start_beats >= 4.0]
    assert {n.pitch for n in bar2} == {38}
    assert len(bar2) == 16
    bar1 = [n for n in notes if n.start_beats < 4.0]
    assert {n.pitch for n in bar1} == {35, 36, 38}


def test_no_fill_when_resolver_returns_none():
    notes = render_sections(
        [SectionRequest(start_bar=1, bars=2, crash_first=False, fill_last_bar=True)],
        resolve_groove=lambda r: BLAST,
        resolve_fill=lambda r: None,
        kit=KIT,
        time_sig=TimeSig(4, 4),
    )
    assert len(notes) == 32


def test_crash_first_adds_crash_and_kick_once():
    offbeat = Grid("g", "s", {"S": ".x" * 8})
    notes = render_sections(
        [SectionRequest(start_bar=2, bars=1, crash_first=True)],
        resolve_groove=lambda r: offbeat,
        resolve_fill=lambda r: None,
        kit=KIT,
        time_sig=TimeSig(4, 4),
        humanize=0,
    )
    first = [n for n in notes if n.start_beats == 4.0]
    assert sorted(n.pitch for n in first) == [36, 49]
    assert all(n.velocity == 124 for n in first)

    # The blast already has a kick on step 1, so it must not be doubled.
    notes = _render([SectionRequest(start_bar=1, bars=1, crash_first=True)])
    at_zero = [n.pitch for n in notes if n.start_beats == 0.0]
    assert sorted(at_zero) == [36, 49]


def test_no_duplicate_notes_when_sections_overlap():
    notes = _render([SectionRequest(1, 2), SectionRequest(2, 2)])
    keys = [(n.pitch, n.start_beats) for n in notes]
    assert len(keys) == len(set(keys))


def test_sections_sorted_and_deterministic():
    reqs = [SectionRequest(3, 2), SectionRequest(1, 2, fill_last_bar=True)]
    a = _render(reqs, seed=7)
    assert a == _render(reqs, seed=7)
    assert a != _render(reqs, seed=8)
    assert a == sorted(a, key=lambda n: (n.start_beats, n.pitch))


def test_kick_alternation_continues_across_sections():
    notes = _render([SectionRequest(1, 1, crash_first=False), SectionRequest(2, 1, crash_first=False)])
    kicks = [n.pitch for n in notes if n.pitch in (35, 36)]
    assert kicks == [36, 35] * 8


def _write_midi(path, hits, tpb=480, time_sig=(4, 4), end_beats=None):
    """hits: list of (beats, pitch, velocity)."""
    mid = mido.MidiFile(ticks_per_beat=tpb)
    track = mido.MidiTrack()
    mid.tracks.append(track)
    track.append(mido.MetaMessage("time_signature", numerator=time_sig[0], denominator=time_sig[1], time=0))
    events = []
    for beats, pitch, vel in hits:
        tick = round(beats * tpb)
        events.append((tick, 1, mido.Message("note_on", note=pitch, velocity=vel, channel=9)))
        events.append((tick + tpb // 8, 0, mido.Message("note_off", note=pitch, velocity=0, channel=9)))
    events.sort(key=lambda e: (e[0], e[1]))
    now = 0
    for tick, _, msg in events:
        track.append(msg.copy(time=tick - now))
        now = tick
    if end_beats is not None:
        now_end = round(end_beats * tpb)
        track.append(mido.MetaMessage("end_of_track", time=max(0, now_end - now)))
    mid.save(path)


def test_midi_import_round_trip(tmp_path):
    hits = [(i * 0.25, 36 if i % 2 == 0 else 38, 100) for i in range(16)]
    hits.append((0.0, 49, 127))
    hits.append((1.0, 42, 40))
    path = tmp_path / "My Blast Beat.mid"
    _write_midi(path, hits, end_beats=4.0)

    grid = midi_to_grid(path)
    assert grid.id == "my_blast_beat"
    assert grid.steps_per_beat == 4
    assert grid.bars == 1
    assert grid.kind == "groove"
    assert grid.lanes["K"] == "x.x.x.x.x.x.x.x."
    assert grid.lanes["S"] == ".x.x.x.x.x.x.x.x"
    assert grid.lanes["C"] == "X..............."
    assert grid.lanes["H"] == "....g..........."

    notes = render_grid(grid, load_kit("gm"))
    assert [(n.start_beats, n.pitch) for n in notes if n.pitch in (36, 38)] == [
        (h[0], h[1]) for h in hits[:16]
    ]


def test_midi_import_picks_32nds_and_bars(tmp_path):
    hits = [(i * 0.125, 36, 100) for i in range(8)] + [(4.0, 38, 100)]
    path = tmp_path / "fast.mid"
    _write_midi(path, hits)
    grid = midi_to_grid(path, id="fast_one")
    assert grid.id == "fast_one"
    assert grid.steps_per_beat == 8
    assert grid.bars == 2
    assert grid.lanes["K"].startswith("xxxxxxxx.")


def test_midi_import_humanized_and_time_sig(tmp_path):
    # Slightly off-grid timing still quantizes to 16ths; 35 falls back to the muldjord map.
    hits = [(0.02, 35, 100), (0.73, 38, 100), (1.49, 35, 100)]
    path = tmp_path / "three.mid"
    _write_midi(path, hits, time_sig=(3, 4))
    grid = midi_to_grid(path)
    assert grid.time_sig == TimeSig(3, 4)
    assert grid.steps == 12
    assert grid.lanes["K"] == "x.....x....."
    assert grid.lanes["S"] == "...x........"


def test_midi_import_triplets(tmp_path):
    hits = [(i / 3, 36, 100) for i in range(12)]
    path = tmp_path / "trip.mid"
    _write_midi(path, hits)
    grid = midi_to_grid(path)
    assert grid.steps_per_beat == 3
    assert grid.lanes["K"] == "x" * 12


def test_midi_import_no_drums(tmp_path):
    path = tmp_path / "empty.mid"
    _write_midi(path, [(0.0, 100, 100)])
    with pytest.raises(ValueError):
        midi_to_grid(path)


RIDE_BLAST = Grid("ride_blast", "s", {"K": "x." * 8, "S": ".x" * 8, "C": "", "H": "x." * 8})


def test_downbeat_after_fill_is_crash_only():
    """One hand is still on the drums after a fill: the next downbeat gets the crash
    and the kick, not the crash plus the groove's cymbal (bar 3 starts at beat 8)."""
    notes = render_sections(
        [
            SectionRequest(start_bar=1, bars=2, crash_first=False, fill_last_bar=True),
            SectionRequest(start_bar=3, bars=1, crash_first=True),
        ],
        resolve_groove=lambda r: RIDE_BLAST,
        resolve_fill=lambda r: FILL,
        kit=KIT,
        time_sig=TimeSig(4, 4),
        humanize=0,
    )
    assert sorted(n.pitch for n in notes if n.start_beats == 8.0) == [36, 49]
    # Later steps of the same bar keep the hi-hat.
    assert 8.5 in starts(notes, 42)


def test_downbeat_after_fill_without_crash_keeps_one_hand():
    notes = render_sections(
        [SectionRequest(start_bar=1, bars=1, crash_first=False, after_fill=True)],
        resolve_groove=lambda r: Grid("g", "s", {"K": "x" + "." * 15, "S": "x" + "." * 15, "H": "x" + "." * 15}),
        resolve_fill=lambda r: None,
        kit=KIT,
        time_sig=TimeSig(4, 4),
        humanize=0,
    )
    assert sorted(n.pitch for n in notes if n.start_beats == 0.0) == [36, 42]


def test_no_after_fill_change_without_a_fill():
    notes = render_sections(
        [SectionRequest(start_bar=1, bars=1, crash_first=True)],
        resolve_groove=lambda r: RIDE_BLAST,
        resolve_fill=lambda r: None,
        kit=KIT,
        time_sig=TimeSig(4, 4),
        humanize=0,
    )
    assert sorted(n.pitch for n in notes if n.start_beats == 0.0) == [36, 42, 49]
