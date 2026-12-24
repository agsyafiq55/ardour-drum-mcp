"""Turn measurements into a ranked list of problems in plain words."""

from __future__ import annotations

from dataclasses import dataclass

from .analyze import BANDS, Clash, Measures

# Loudness (LUFS) a finished song in this style usually lands in; see guides/workflow.md.
STYLES = {"general": (-14.0, -9.0), "metal": (-11.0, -8.0)}
PEAK_LIMIT = -1.0
# Commercial songs average about -5 dB per octave between 100 Hz and 4 kHz (Pestana et al., AES 135, 2013).
# In whole bands, relative to the mids, that is:
TYPICAL = {"low mids": 2.5, "mids": 0.0, "presence": -6.0}
TYPICAL_TOLERANCE = 6.0
REFERENCE_TOLERANCE = 3.0
SHOWN_PROBLEMS = 6


@dataclass
class Problem:
    weight: float  # higher = fix sooner
    text: str


def find_problems(
    mix: Measures,
    groups: dict[str, Measures | None],
    stands_out: dict[str, float],
    clashes: list[Clash],
    style: str,
    reference: Measures | None,
) -> list[Problem]:
    found: list[Problem] = []

    def add(weight: float, text: str) -> None:
        found.append(Problem(weight, text))

    if mix.clipped:
        add(10, f"The mix clips ({mix.clipped} samples over full scale). Lower the Master input or the loudest tracks.")
    elif mix.true_peak > PEAK_LIMIT + 0.2:
        add(5, f"True peak is {mix.true_peak:.1f} dBTP; streaming services need {PEAK_LIMIT:g} or lower. "
               "Lower the limiter's ceiling.")
    for name, m in groups.items():
        if m is None:
            add(9, f"{name} is silent. Check for a missing plugin, a mute or a missing connection.")
        elif m.mono_loss < -4.5:
            add(6, f"{name} loses {-m.mono_loss:.1f} dB in mono (phones, clubs): left and right cancel out. "
                   "Look for a copied and delayed take, or a flipped polarity.")
        if m and m.bands["bass"] > -12 and m.low_match < 0.5:
            add(5, f"{name} has different low end left and right. Bass below 120 Hz should be the same on both sides.")
    for name, level in stands_out.items():
        if level < 0:
            add(8 if level < -3 else 6,
                f"{name} is hard to hear: even its clearest frequencies sit {-level:.1f} dB under the rest.")
    for c in clashes[:4]:
        # The louder one is easiest to make clear, but a vocal should win.
        keep, give = (c.b, c.a) if c.b == "vocals" else (c.a, c.b)
        cut = "2-3 dB" if keep == c.a else f"about {c.gap + 3:.0f} dB, or cut less and raise {keep}"
        add(3 + 2 * c.share, f"{c.a} and {c.b} fight in the {_band(c.band)} for {c.share:.0%} of the time they play "
                             f"together ({c.a}: {c.gap:.1f} dB louder there). To make {keep} clear, cut {give} there by "
                             f"{cut}. Swap them if {give} matters more. Success = {keep} stands out more.")

    if reference:
        for band in BANDS:
            diff = mix.bands[band] - reference.bands[band]
            if abs(diff) > REFERENCE_TOLERANCE:
                add(min(7, 3 + abs(diff) / 2), f"{_title(band)}: {abs(diff):.1f} dB "
                                       f"{'more' if diff > 0 else 'less'} than the reference.")
    else:
        for band, typical in TYPICAL.items():
            diff = mix.bands[band] - mix.bands["mids"] - typical
            if abs(diff) > TYPICAL_TOLERANCE:
                add(min(5, 1 + abs(diff) / 4), f"{_title(band)}: about {abs(diff):.0f} dB "
                                       f"{'more' if diff > 0 else 'less'} than an average released song "
                                       "(rough guide; a reference song gives a better answer).")
    if abs(mix.lean) > 1.5:
        add(4, f"The mix leans {'left' if mix.lean > 0 else 'right'} by {abs(mix.lean):.1f} dB.")

    low, high = STYLES[style]
    if reference:
        low, high = reference.lufs - 1.5, reference.lufs + 1.5
    if mix.lufs < low:
        add(2, f"{low - mix.lufs:.1f} dB quieter than the target ({low:.0f} to {high:.0f} LUFS). "
               "Fix this last, with the limiter.")
    elif mix.lufs > high:
        add(4, f"{mix.lufs - high:.1f} dB louder than the target ({low:.0f} to {high:.0f} LUFS). "
               "Services will turn it down, so you lose punch for nothing.")
    if mix.punch < 8:
        add(5, f"Squashed: peaks are only {mix.punch:.1f} dB above the average. Ease off the limiter or compressors.")
    return sorted(found, key=lambda p: -p.weight)


def _band(name: str) -> str:
    lo, hi = BANDS[name]
    fmt = lambda f: f"{f / 1000:g} kHz" if f >= 1000 else f"{f} Hz"  # noqa: E731
    return f"{name} ({fmt(lo)}-{fmt(hi)})"


def _title(name: str) -> str:
    text = _band(name)
    return text[0].upper() + text[1:]


def clock(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def mix_lines(m: Measures, title: str = "Mix") -> list[str]:
    return [
        f"{title}: {m.lufs:.1f} LUFS (loudest part {m.loudest:.1f}, swing {m.swing:.1f} LU), "
        f"true peak {m.true_peak:.1f} dBTP, punch {m.punch:.1f} dB",
        "  tone: " + ", ".join(f"{b} {v:.1f}" for b, v in m.bands.items()) + " (dB of the total)",
        f"  stereo: sides {m.side:.1f} dB vs middle, mono change {m.mono_loss:.1f} dB, "
        f"low end left/right match {m.low_match:.2f}",
    ]


def group_lines(groups: dict[str, Measures | None], tracks: dict[str, list[str]],
                stands_out: dict[str, float], resting: set[str]) -> list[str]:
    lines = ["Groups (before the Master's plugins):"]
    for name, m in groups.items():
        silent = "doesn't play here" if name in resting else "silent"
        level = silent if m is None else f"{m.lufs:.1f} LUFS"
        clear = f", stands out by {stands_out[name]:+.1f} dB" if name in stands_out and m else ""
        lines.append(f"  {name}: {level}{clear} [{', '.join(tracks.get(name, []))}]")
    return lines


def problem_lines(problems: list[Problem]) -> list[str]:
    if not problems:
        return ["No problems found by measurement. Ask the user to listen before calling it finished."]
    lines = ["Problems, most important first:"]
    lines += [f"  {i}. {p.text}" for i, p in enumerate(problems[:SHOWN_PROBLEMS], 1)]
    if len(problems) > SHOWN_PROBLEMS:
        lines.append(f"  (+{len(problems) - SHOWN_PROBLEMS} smaller ones)")
    return lines


def change_lines(old: dict, new: dict) -> list[str]:
    """What moved since the last check of the same part of the song."""
    moved = []

    def note(label: str, a: float | None, b: float | None, least: float) -> None:
        if a is not None and b is not None and abs(b - a) >= least:
            moved.append(f"  {label}: {a:.1f} -> {b:.1f}")

    a, b = old["mix"], new["mix"]
    note("loudness (LUFS)", a["lufs"], b["lufs"], 0.3)
    note("true peak (dBTP)", a["true_peak"], b["true_peak"], 0.3)
    note("punch (dB)", a["punch"], b["punch"], 0.5)
    for band in BANDS:
        note(band, a["bands"][band], b["bands"][band], 0.5)
    for g in new["groups"]:
        note(f"{g} level (LUFS)", old["groups"].get(g), new["groups"][g], 0.3)
        note(f"{g} stands out (dB)", old["stands_out"].get(g), new["stands_out"].get(g), 0.5)
    was = {tuple(sorted(c[:2])) + (c[2],): c[3] for c in old.get("clashes", [])}
    now = {tuple(sorted(c[:2])) + (c[2],): c[3] for c in new.get("clashes", [])}
    for key in sorted(was.keys() | now.keys()):
        before, after = was.get(key), now.get(key)
        if before is None or after is None or abs(after - before) >= 0.05:
            shown = [f"{x:.0%}" if x is not None else "under 35%" for x in (before, after)]
            moved.append(f"  {key[0]} and {key[1]} fight in the {key[2]}: {shown[0]} -> {shown[1]}")
    count = f"Problems: {old['problems']} -> {new['problems']}"
    return [f"Since the last check. {count}", *(moved or ["  no measurable change"])]
