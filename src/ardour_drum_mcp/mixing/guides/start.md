# Mixing with these tools: start here

For someone with no mixing knowledge: use plain words, explain a term the first time, and make the technical choices yourself. Ask only about taste.

## What "listening" means here

You can't hear audio. `check_mix` renders the song and measures it. Measurements catch real faults (buried parts, clashes, clipping, wrong loudness). They can't tell whether a mix is exciting. So never say it "sounds great": say what was measured, and ask the user to listen.

## Before the first change

1. Ask the user to save in Ardour: `check_mix` reads the saved session. Then ask for: the genre, one released song they'd like to sound close to (a file on disk), and anything that already bothers them.
2. Ask whether the open session is a copy. If it is, call `mark_mix_copy`. If not, have them close Ardour, duplicate the session folder and open the duplicate.
3. Run `check_mix` for the whole song, with `reference` if there is one and `style="metal"` for metal. Fix wrong group guesses with `groups`.
4. Run `mixer_overview`. Look for causes: a plugin bypassed, a boost on two tracks at the same frequency, a fader far from the others.

## The loop

Work in this order. A later step can't rescue an earlier one.

1. **Faults**: clipping, silent groups, cut-off endings, parts that vanish in mono.
2. **Balance**: faders and pans only. Most mixes are mostly this.
3. **Tone**: cut what clashes. EQ cuts before boosts, boosts up to 3 dB.
4. **Dynamics**: compression where a part jumps out and disappears.
5. **Space**: reverb and delay, less than you think.
6. **Master**: glue, limiter, then loudness last.

Each pass:

1. Pick the 1-3 most important problems. One problem, one change.
2. Preview with `apply_mix`, explain each change in a sentence, and get the user's OK.
3. Write it, then `check_mix` again on the same part. A loud 8-16 bar part is quicker; check the whole song at the end of a pass.
4. Keep a change only if its own number got better and nothing else got worse. Otherwise `undo_mix`.

After 3 passes, stop and ask the user to compare the two listening files from the report: before any of your changes, and now. They have equal loudness, because the louder one always seems better.

## Reading the report

| Number | Meaning | Usual |
|---|---|---|
| LUFS | loudness as people hear it | -14 to -9; metal -11 to -8 |
| true peak | highest point, also between samples | -1 dBTP or lower |
| punch | peaks above the average | 8 dB or more |
| tone | share of each frequency range | compare with a reference, not with a fixed number |
| stands out by | how far a group's clearest frequencies rise above everything else | above 0 dB; lead vocal and snare want more |
| mono change | what's lost on a phone or club system | 0 to -3 dB |

The tone check without a reference compares with an average of released songs across genres. Treat it as a hint. Small changes (under 0.5 dB in a group) can be randomness from drum samplers, not your change.

## First moves for common problems

| Problem | Try first |
|---|---|
| A group is hard to hear | lower what covers it by 1-2 dB, before raising it |
| Two groups fight in a range | follow the report: trimming the louder one a little only makes them more equal. Judge by "stands out" |
| Too much low mids ("muddy") | cut 200-400 Hz on guitars, keys or room mics |
| Too much presence ("harsh") | cut 2-5 kHz on cymbals, distorted guitars or vocals |
| Bass and kick fight | give one 50-70 Hz and the other 80-120 Hz; cut each where the other lives |
| Quiet master | limiter input up, 1-2 dB at a time, watching punch |
| An instrument "has notes but rendered silent" | the user opens its plugin and checks the kit is loaded. In DrumGizmo, also set the disk cache limit again: a saved limit above 2 GB can turn negative, which plays nothing |
| Squashed | raise compressor thresholds, slow attacks, less limiter |

## Rules

- Fix only what was flagged or what the user asked for. Leave the rest alone.
- Never raise everything. If all faders go up, turn the Master down instead.
- After changing drums or the Master, check the fastest section for pumping (the whole mix dipping on each kick).
- Automation (volume that changes over time), sidechain inputs and region fades aren't available. Give the user exact moves to draw: track, bars, dB.

## More guides

`mixing_guide(topic)`: `general` (pop, rock, acoustic, electronic), `workflow` (levels, buses, loudness), `drums`, `guitars`, `bass`, `vocals`, `sections`, `master-bus`, `black-metal`, `ardour-plugins` (which plugin for which job), `sources`. The instrument guides were written for metal; the methods carry over, the exact numbers may not.
