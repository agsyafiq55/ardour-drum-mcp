# Where drum patterns come from

Researched December 2026. Re-check licenses before relying on any of these.

## What ships in the repo

Only original grids in `src/ardour_drum_mcp/patterns/builtin/` (MIT). New built-ins must be written by hand from style knowledge (`styles.md`), never transcribed from a pack, a song or a book.

## User packs (stay on the user's machine)

Put `.mid` or `.txt` files in a folder and add it to `PATTERN_DIRS`, or drop them into `patterns/user/` (gitignored). MIDI is converted to grids on load. Never commit them.

Commercial packs that work: Omegastation (free teasers on Gumroad + full black metal pack), It Might Get Loud *Black Metal Essentials*, Toontrack *Black Metal MIDI* / *Metal Beats* / *Library of the Extreme*, Cinderhall *Metal Drums*. Their licenses allow use in music but forbid redistribution.

## Open sources checked

There is **no open, permissively licensed metal drum MIDI collection**.

| Source | License | Metal? | Verdict |
|---|---|---|---|
| [Groove MIDI Dataset](https://magenta.tensorflow.org/datasets/groove) (Magenta, 1,150 human performances) | CC BY 4.0 | No (18 genres; rock and punk closest) | Good for deriving humanize statistics (timing/velocity per limb) with attribution; don't ship the files |
| [E-GMD](https://magenta.tensorflow.org/datasets/e-gmd) | CC BY 4.0 | No | Same as GMD, mostly audio |
| [Wikimedia Commons drum-pattern MIDI](https://commons.wikimedia.org/wiki/Category:MIDI_files_of_drum_patterns) | public domain | 2 short blast examples | Already covered by built-ins |
| [StickFlow drum patterns](https://github.com/jkobti/stickflow-drum-patterns) | CC0 vs CC BY 4.0 (files disagree) | No (rock/funk grooves, fills, rudiments) | Skip until the license is clear |
| [DrumBeatRepo](https://github.com/Babali42/drumbeatrepo) | CC BY-SA 4.0 content | unknown | ShareAlike doesn't fit an MIT repo |
| [DrumMachinePatterns260](https://github.com/stephenhandley/DrumMachinePatterns) / [pydrums](https://github.com/scribbletune/pydrums) | no license; transcribed from a copyrighted book | No | Skip |
| [fsecada01/midi-drums](https://github.com/fsecada01/midi-drums) | MIT (code generator) | death, thrash, doom, power templates in code | Ideas only |
| [ADTOF](https://github.com/MZehren/ADTOF), Drum Groove Corpora | CC BY-NC(-SA) | some heavy metal | Non-commercial: skip |
| Lakh MIDI | mixed / unknown | some | Never commit (CLAUDE.md) |

## How to grow the library instead

1. Write original grids for missing styles (`docs/grid-format.md`) and run `pytest tests/test_builtin_playable.py`.
2. Use the user's own packs through `PATTERN_DIRS`.
3. Later: derive per-limb timing and velocity statistics from the Groove MIDI Dataset for humanize (roadmap §2), credited in the README.
