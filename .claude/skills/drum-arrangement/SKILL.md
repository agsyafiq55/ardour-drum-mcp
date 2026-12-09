---
name: drum-arrangement
description: Plan and write drum parts for an Ardour song with the ardour-drums MCP server - choosing a groove style per section, fills, crashes, tempo-appropriate patterns and genre rules (black metal first). Use when generating, arranging, varying or reviewing drums, picking patterns with list_patterns/get_pattern/generate_drums, or asking which beat fits a riff or section.
---

# Drum arrangement

Claude makes the musical decisions; the server turns them into exact-timed notes. This skill is the knowledge behind those decisions. The core is genre-agnostic; genre files hold the specifics.

## Workflow

1. `song_overview`: tempo map, meters, sections, what plays where (density per section).
2. Name the **intensity** of each section (low / mid / high / peak) from density, tempo and where it sits in the song. See `references/arrangement.md`.
3. Map intensity + tempo + meter to a **style** with `references/styles.md`, then pick a grid with `list_patterns(style=..., bpm=..., time_sig=...)` and `get_pattern`. Prefer one groove per section and a variation (bell, china, 2-bar turn) for the second half rather than a new style.
4. Fills: last bar before a real change only (`fill_last_bar=True`), crash on the next downbeat (`crash_first=True`). Never a fill that cuts into the middle of a blast bar.
5. `generate_drums(write=False)` and show the preview as a table: section, bars, style, pattern id, fill. Default `humanize=6`; `flat_kick=True` for a modern/polished record. Write only after the user confirms.
6. Read back after writing (note counts per region) and report.

## Hard rules

- Playable by one drummer: max 2 hands + 2 feet at once, a hand no faster than ~90 ms per stroke, kicks no closer than ~85 ms (`tests/test_builtin_playable.py` checks every built-in grid). Check bpm against the grid's range before picking.
- Sections can't cross a meter change; split at the change bar.
- Write to the "AI Drums" track, never the user's drum track unless they name it. Work on a session copy.
- When the user flags one problem, change only that one.
- Don't mirror guitar note onsets (tremolo picking is constant); use tempo, meter, section edges, riff density and chord-change timing.

## Read these when needed

| When | Read |
|---|---|
| Choosing a style for a tempo / feel, or the user names a beat ("blast", "d-beat", "gallop") | `references/styles.md` |
| Laying out a whole song: intensity curve, where fills and crashes go, contrast before a drop | `references/arrangement.md` |
| Setting velocities, accents, ghost notes, the `humanize` value, or the part sounds robotic / too even | `references/velocity-humanize.md` |
| The song is black metal (or the user says raw / atmospheric / second-wave) | `references/black-metal.md` |
| The user wants more or different patterns, or asks about MIDI packs and licenses | `references/pattern-sources.md` |
| Grid syntax for writing a new pattern | `docs/grid-format.md` |
