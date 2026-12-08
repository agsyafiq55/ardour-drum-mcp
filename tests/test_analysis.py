from ardour_drum_mcp.analysis import (
    activity,
    detect_sections,
    section_source,
    tempo_at,
    tempo_segments,
    track_spans,
)
from ardour_drum_mcp.analysis.structure import _chunk_sizes
from ardour_drum_mcp.models import (
    Marker,
    RegionSpan,
    Section,
    SongInfo,
    TempoPoint,
    TimeSig,
    TrackInfo,
)

FOUR = TimeSig(4, 4)
THREE = TimeSig(3, 4)


def song(length, tracks=(), markers=(), tempo=None):
    return SongInfo(
        tempo=tempo or [TempoPoint(1, 120, FOUR)],
        markers=list(markers),
        tracks=list(tracks),
        length_bars=length,
    )


def track(name, *spans, kind="audio", density=()):
    regions = [RegionSpan(f"{name}.{i}", a, b) for i, (a, b) in enumerate(spans)]
    return TrackInfo(name, kind, regions, list(density))


def spans(sections):
    return [(s.start_bar, s.bars) for s in sections]


def assert_covers(sections, length):
    bar = 1
    for s in sections:
        assert s.start_bar == bar and s.bars >= 1
        bar += s.bars
    assert bar == length + 1


def test_markers_make_sections():
    s = song(
        40,
        markers=[Marker("Verse", 9), Marker("Chorus", 24.6), Marker("Outro", 33)],
        tracks=[track("Gtr", (1, 41))],
    )
    sections = detect_sections(s)
    assert [x.name for x in sections] == ["Start", "Verse", "Chorus", "Outro"]
    assert spans(sections) == [(1, 8), (9, 16), (25, 8), (33, 8)]
    assert section_source(s) == "markers"


def test_one_marker_is_not_enough():
    s = song(16, markers=[Marker("Loop", 5)])
    assert section_source(s) == "8-bar blocks"
    assert spans(detect_sections(s)) == [(1, 8), (9, 8)]


def test_markers_outside_song_ignored():
    s = song(16, markers=[Marker("a", 1), Marker("end", 17), Marker("way after", 99)])
    assert section_source(s) == "8-bar blocks"


def test_region_edges_with_short_section_merged():
    # Edges at 9, 11 and 17: the 2-bar piece 9-10 is too short and gets merged.
    # Bar 9 has two edges (stronger), bar 11 only one, so 11 goes.
    s = song(
        24,
        tracks=[
            track("Gtr L", (1, 9), (9, 25)),
            track("Gtr R", (11, 17)),
            track("Vox", (17, 25)),
        ],
    )
    sections = detect_sections(s)
    assert spans(sections) == [(1, 8), (9, 8), (17, 8)]
    assert [x.name for x in sections] == ["Part 1", "Part 2", "Part 3"]
    assert section_source(s) == "region edges"


def test_fractional_region_edges_round_to_bars():
    s = song(16, tracks=[track("Gtr", (1, 8.6)), track("Bass", (9.2, 17))])
    assert spans(detect_sections(s)) == [(1, 8), (9, 8)]


def test_long_section_split():
    s = song(59, tracks=[track("Gtr", (1, 60))])
    assert spans(detect_sections(s)) == [(1, 16), (17, 16), (33, 16), (49, 11)]


def test_marker_section_split_keeps_name():
    s = song(40, markers=[Marker("Intro", 1), Marker("Blast", 9)])
    names = [x.name for x in detect_sections(s)]
    assert names == ["Intro", "Blast (1/2)", "Blast (2/2)"]


def test_chunk_sizes():
    assert _chunk_sizes(16, 4, 16) == [16]
    assert _chunk_sizes(40, 4, 16) == [16, 16, 8]
    assert _chunk_sizes(17, 4, 16) == [8, 9]
    assert _chunk_sizes(33, 4, 16) == [12, 12, 9]


def test_empty_song_falls_back_to_8_bar_blocks():
    s = song(26)
    assert spans(detect_sections(s)) == [(1, 8), (9, 8), (17, 10)]


def test_no_length_no_regions_gives_nothing():
    assert detect_sections(song(0)) == []


def test_length_from_regions_when_unknown():
    s = song(0, tracks=[track("Gtr", (1, 13))])
    assert_covers(detect_sections(s), 12)


def test_full_coverage_messy_song():
    s = song(
        97,
        tracks=[
            track("A", (1, 3), (3.5, 7), (12, 50)),
            track("B", (2, 30), (31, 33), (60, 98)),
            track("C", (45, 46), kind="midi"),
        ],
    )
    for min_bars, max_bars in ((4, 16), (2, 8), (8, 32)):
        sections = detect_sections(s, min_bars, max_bars)
        assert_covers(sections, 97)
        assert all(x.bars <= max_bars for x in sections)


# ---- tempo map ----

MAP = [
    TempoPoint(1, 120, THREE),
    TempoPoint(22, 160, FOUR),
    TempoPoint(105, 130, FOUR),
]


def test_tempo_at_and_segments():
    s = song(132, tempo=MAP)
    assert tempo_at(s, 1).time_sig == THREE
    assert tempo_at(s, 21).bpm == 120
    assert tempo_at(s, 22).bpm == 160
    assert tempo_at(s, 132).bpm == 130
    assert [(a, b, p.bpm) for a, b, p in tempo_segments(s)] == [
        (1, 21, 120),
        (22, 104, 160),
        (105, 132, 130),
    ]


def test_tempo_changes_split_sections_in_every_mode():
    with_regions = song(132, tempo=MAP, tracks=[track("Gtr", (1, 133))])
    with_markers = song(132, tempo=MAP, markers=[Marker("A", 1), Marker("B", 100)])
    empty = song(132, tempo=MAP)
    for s in (with_regions, with_markers, empty):
        sections = detect_sections(s)
        assert_covers(sections, 132)
        starts = [x.start_bar for x in sections]
        assert 22 in starts and 105 in starts, s
        for x in sections:
            # A section never crosses a change.
            assert not (x.start_bar < 22 < x.start_bar + x.bars)
            assert not (x.start_bar < 105 < x.start_bar + x.bars)


def test_tempo_change_beats_min_bars():
    # A region edge at bar 20 would leave 2 bars before the change at 22; the
    # region edge is dropped, the change stays.
    s = song(40, tempo=[TempoPoint(1, 120, THREE), TempoPoint(22, 160, FOUR)],
             tracks=[track("Gtr", (1, 20), (20, 41))])
    assert spans(detect_sections(s)) == [(1, 16), (17, 5), (22, 8), (30, 11)]


def test_short_section_between_two_changes_stays():
    s = song(30, tempo=[TempoPoint(1, 120, FOUR), TempoPoint(9, 100, THREE), TempoPoint(11, 120, FOUR)],
             tracks=[track("Gtr", (1, 31))])
    assert (9, 2) in spans(detect_sections(s))


# ---- activity / spans ----


def test_activity():
    s = song(
        16,
        tracks=[
            track("Gtr", (1, 17)),
            track("Vox", (9, 17)),
            track("Synth", (1, 9), kind="midi", density=[4] * 8 + [0] * 8),
        ],
    )
    intro = activity(s, Section("Part 1", 1, 8))
    assert intro["audio"] == ["Gtr"]
    assert intro["midi"] == ["Synth"]
    assert intro["midi_density"] == {"Synth": 4.0}
    rest = activity(s, Section("Part 2", 9, 8))
    assert rest["audio"] == ["Gtr", "Vox"]
    assert rest["midi"] == []


def test_track_spans_merge_touching_regions():
    t = track("Gtr L", (1, 10), (10, 25.5), (26, 85))
    assert track_spans(t) == [(1, 25), (26, 84)]
