"""Read-only check against a running Ardour: prints what song_info() sees.

Usage: .venv/bin/python scripts/smoke_ardour.py [url]
"""

import asyncio
import sys

from ardour_drum_mcp.ardour.client import ArdourClient, ArdourError


def fmt_bar(bar: float) -> str:
    return f"{bar:g}"


async def main() -> int:
    url = sys.argv[1] if len(sys.argv) > 1 else None
    try:
        async with ArdourClient(url) as ardour:
            song = await ardour.song_info()
    except ArdourError as e:
        print(f"ERROR: {e}")
        return 1

    print(f"Length: {song.length_bars} bars")
    print("Tempo map:")
    for i, p in enumerate(song.tempo):
        end = song.tempo[i + 1].bar if i + 1 < len(song.tempo) else song.length_bars + 1
        print(f"  bars {fmt_bar(p.bar)}-{fmt_bar(end - 1)}: {p.time_sig.numerator}/{p.time_sig.denominator} @ {p.bpm:g} bpm")
    print(f"Markers ({len(song.markers)}):")
    for m in song.markers:
        print(f"  bar {fmt_bar(m.bar)}: {m.name}")
    print(f"Tracks ({len(song.tracks)}):")
    for t in song.tracks:
        spans = ", ".join(f"{fmt_bar(r.start_bar)}-{fmt_bar(r.end_bar)}" for r in t.regions) or "no regions"
        print(f"  [{t.kind}] {t.name}: {spans}")
        if t.density:
            busy = sum(1 for n in t.density if n)
            print(f"      notes: {sum(t.density)} total, {busy} bars with notes, max {max(t.density)}/bar")
    if ardour.warnings:
        print("Warnings:")
        for w in ardour.warnings:
            print(f"  - {w}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
