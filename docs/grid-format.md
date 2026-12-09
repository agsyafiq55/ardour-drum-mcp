# Drum grid format

Patterns are plain text files (`.txt`). Each one holds a header and one line per drum lane.

```
id: trad_blast_ride
style: traditional_blast
kind: groove
bpm: 160-240
steps_per_beat: 4
time_sig: 4/4
bars: 1
tags: blast, fast
description: Kick and snare alternate on 16ths, crash ride on every beat
K: x.x.x.x.x.x.x.x.
S: .x.x.x.x.x.x.x.x
C: x...x...x...x...
```

## Header keys
| Key | Required | Meaning |
|---|---|---|
| `id` | yes | Unique, `snake_case` |
| `style` | yes | e.g. `traditional_blast`, `hammer_blast`, `bomb_blast`, `skank_beat`, `gravity_blast`, `euro_blast`, `d_beat`, `polka`, `double_bass`, `gallop`, `six_eight`, `half_time`, `fill` |
| `kind` | no | `groove` (default) or `fill` |
| `bpm` | no | Range `min-max` or single number |
| `steps_per_beat` | no | Cells per quarter note. `4` = 16ths (default), `8` = 32nds, `3`/`6` = triplets |
| `time_sig` | no | Default `4/4` |
| `bars` | no | Default `1` |
| `tags` | no | Comma-separated |
| `description` | no | One line |

## Lanes
`K` kick, `S` snare, `H` hihat closed, `O` hihat open, `P` hihat pedal, `R` ride, `B` ride bell, `C` crash, `C2` second crash, `X` china, `T1` high tom, `T2` mid tom, `F1`/`F2` floor toms.

## Cells
| Cell | Meaning | Base velocity |
|---|---|---|
| `x` | hit | 100 |
| `X` | accent | 124 |
| `g` | ghost | 50 |
| `.` | rest | |

Spaces and `|` inside a lane are ignored, so `x.x.|x.x.` is fine for readability.

## Rules
- Every lane must have exactly `steps_per_beat * beats_per_bar * bars` cells (4/4 at 4 steps per beat: 16 per bar).
- Lines starting with `#` are comments. Lane names are case-sensitive; header keys are not.
- Kick alternation between feet (MuldjordKit `KDrumL`/`KDrumR`) is handled by the kit map, not the grid.
