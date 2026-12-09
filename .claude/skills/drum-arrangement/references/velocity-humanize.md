# Velocity and humanization

How to make programmed drums sound played, and how the engine should humanize. Researched December 2026. The pages could not be fetched from the research session, so numbers come from search excerpts of the cited sources: treat them as starting points.

Labels: [C] consensus, [D] sources disagree, [O] one source, [S] measured in a study, [I] our inference, [L] learned in our own session.

## What the engine does (`engine/humanize.py`)

`generate_drums(humanize=N, flat_kick=False)`; grid cells are `x` = 100, `X` = 124, `g` = 50.

| `humanize` | Result |
|---|---|
| 0 | exactly on the grid, grid velocities (for testing or a deliberately mechanical part) |
| 6 (default) | the full model below at the session's measured amounts |
| 10-20 | looser: more drift in velocity and timing; accents stay the same |
| 40 | maximum; timing is still capped at 10% of a step |

What the default does:
- **Accents:** cymbals +4 on the beat, -4 on the "&", -7 on 16ths; drums +2/0/-2. +3 on each bar's first beat, +6 on the first beat of every 4-bar phrase.
- **Fills:** -10 at the start rising to +8 at the end (crescendo into the crash). After a fill, the next downbeat is crash + kick only.
- **Fast runs:** snare, toms and kick lose 2-8 velocity when strokes on that drum are closer than 170 / 125 / 85 ms.
- **Alternation:** every second stroke of a fast run is the weaker hand (-4); every second kick is the second foot (-4).
- **Floors:** ride bell and china ≥ 110; ghost notes ≤ 75.
- **Drift:** each limb's velocity and timing follow a slow random walk (correlated hit to hit) plus small jitter. Timing spread: kick ~2 ms, snare ~3, toms ~3.5, cymbals ~4; capped at 10% of a step; never outside the section.
- **`flat_kick=True`:** kick velocity stays exactly on the grid (modern, triggered sound). Kick timing is still humanized.

Choosing: raw/organic black metal → default; modern/polished → `flat_kick=True`; the user says it sounds sloppy → lower (3-4); robotic → 8-12. Check the user's kit/DrumGizmo timing humanizer is off (see below).

## Velocity

### The rule everyone agrees on [C]

Never everything at 127, never everything at one value: a constant velocity is what makes the "machine-gun" sound. Variation should be **patterned** (accents, hand alternation, phrase shape) more than random.

### Starting values

| Part | Velocity | Source |
|---|---|---|
| Blast snare, main hits | 100-115 (Drumkit From Hell article), 95-110, 90-110, 95-115 [D]; one article instead keeps blasts at 118-126 | Nail The Mix library articles |
| Blast accents | first beat of a phrase slightly higher, up to 120-127 [C] | Nail The Mix |
| Alternating hits | every other hit 3-5 lower, or alternate ~110/120 [O] | Nail The Mix |
| Ghost notes | 20-40 or 30-50 [D] | Nail The Mix |
| Hi-hat / ride 8ths | on-beats louder than off-beats; e.g. 110/95 alternating, or off-beats ~86-94 against 100 [C on the shape, O on values] | Sweetwater, Native Instruments, MusicRadar |
| Off-beat accent feel | swap the shape: accent the "&" (driving rock/punk, skank) [O] | MusicRadar |
| Fills | crescendo: velocity rises through the fill into the crash [C] | MusicRadar, Sweetwater |
| Flams | grace note softer, main note slightly *above* average [O] | MusicRadar |
| Double kick | vary (e.g. 92/104 lead/second foot) for a played feel [O], **or** keep flat for a modern triggered metal sound [O] | Toontrack forum; Computer Music; Mynett (mixing research) |
| Ride bell, china (sampled kits) | ≥ 110, below that DrumGizmo picks weak samples [L] | our session |

### Why fast passages are softer [O/I]

A real drummer can't hit full force at blast speed: stroke height drops as speed rises. DrumGizmo's velocity humanizer models exactly this ("attack: how quickly the velocity gets reduced when playing fast notes; release: how quickly the drummer regains the velocity when there are spaces"). In grids: blasts with main hits around 100-110 and accents at 120+ sound more real than a blast at 124 throughout.

Conflict to keep in mind: lower velocities pick softer samples, and on some cymbals (bell, china) those sound weak [L]. Apply the speed-based drop to snare and kick, keep a floor of ~110 on bell and china.

### Genre choice: flat or dynamic kick

- **Modern/polished metal**: flat kick velocity (sample-like consistency) is a valid aesthetic [O: Computer Music, Mynett].
- **Raw/organic black metal**: varied kick and snare velocities, phrase accents, softer during long blasts.
Ask the user, or follow the existing drum track if there is one.

## Timing

### What drummers actually do [S]

| Finding | Source |
|---|---|
| Timing spread (SD) in funk: hi-hat 10.3 ms, kick 10.5 ms, snare 15.9 ms | Kilchenmann & Senn 2015 (Frontiers in Psychology) |
| Swing drummer SD 17.7 ms | same |
| Mean SDs across reviewed studies: 11-19 ms | Carter & von Appen ("Measuring the myth") |
| Hi-hat is the most precise, then snare, then kick | "Timing Is Everything... Or Is It?" |
| "Laid back": 3 ms (hi-hat) to 17 ms (snare) behind the click; "ahead" strokes 9-18 ms earlier than laid-back ones; the snare moves most | Kilchenmann & Senn 2011 ("Play in time, but don't play time") |
| Professional drummers range from 0 to 50+ ms deviation depending on feel and instrument | Sioros et al., ISMIR 2019 |
| Skilled players can line hits up within < 6 ms | ZGMTH, microtiming in early funk |

These are mid-tempo grooves with intentional feel. At metal tempos, a 16th is only 60-80 ms long, so absolute deviations must be much smaller [I].

### What sounds human: correlated, not random [S]

- Hennig et al. 2011 (PLoS ONE): listeners strongly preferred **long-range correlated** timing fluctuations (like real drummers' 1/f-type drift) over uncorrelated (white-noise) ones. DAW humanize functions that are "essentially random number generators" sound less human.
- Räsänen et al. 2015 (PLoS ONE, Jeff Porcaro's hi-hat): both hit intervals **and amplitudes** have long-range correlations, and each 2-bar phrase has its own amplitude pattern. A 2019 follow-up (132 recordings) found the exact correlation structure isn't universal, but correlation itself is common.
- Practical reading [I]: model each limb's timing and velocity offset as a slow random walk (e.g. AR(1) with ρ ≈ 0.8-0.95 per hit) plus a little white jitter, not independent noise per note.

### Starting values for programmed metal [L/I]

| Limb | Timing jitter | Systematic offset |
|---|---|---|
| Kick | ±2 ms [L] (blogs: 2-8 ms) | none; on the grid in metal |
| Snare | ±3 ms [L] | 0 at fast tempos; up to +5-10 ms late in slow, half-time grooves for a heavier feel [I from Senn] |
| Toms | ±3.5 ms [L] | whole tom fill a few ms early (low toms speak slowly) [O: MusicRadar] |
| Cymbals / hats | ±4 ms [L] (blogs: ±5-10) | 2-6 ms early in driving parts [O] |

Caps [I]: never move a note more than ~10-15% of its step (at 240 bpm 16ths = 62 ms, so ≤ 6-9 ms), so fast patterns don't collapse or swap order. Flams: grace note ~15-30 ms before the main note [I, no source found].

Our session [L]: these per-limb values plus a slow velocity drift per phrase and a slightly stronger lead foot "made the drums sound played rather than programmed".

## DrumGizmo's own humanizers

From the DrumGizmo man page (options `-x`/GUI, names may differ by version):

| Humanizer | Options | Notes |
|---|---|---|
| Velocity | `attack`, `release` (fast-note velocity drop and recovery), `stddev` (how far from the input velocity the chosen sample may be) | works on sample choice; fine to leave on lightly |
| Timing | `laidback` (±100 ms shift), `tightness` (0-1), `regain` (0-1, how fast it catches up) | **adds latency**; Ardour users reported drums ~100 ms late until it was turned off |

Rule [I]: humanize in one place. If the MIDI from `generate_drums` is humanized in timing, keep DrumGizmo's timing humanizer off. Its velocity humanizer can stay on with a small stddev.

## Checklist for a part

1. Accents on phrase starts (bar 1 of 2/4/8), on-beats louder than off-beats on cymbals.
2. Blasts/fast passages: main hits ~100-110, accents 120+; bell/china ≥ 110.
3. Fills crescendo into the crash; crash with the kick at full velocity.
4. Kick: flat (modern) or varied lead/second foot (organic), per the user's choice.
5. Timing: small correlated per-limb drift, capped at ~10-15% of the step; no timing humanize at all is better than white noise on fast blasts.
6. One humanizer only (ours or DrumGizmo's timing humanizer, not both).

## Sources

- Nail The Mix, blast beats: https://www.nailthemix.com/how-to-mix-blast-beats
- Nail The Mix, Drumkit From Hell / modern metal programming: https://www.nailthemix.com/drumkit-from-hell
- Nail The Mix, MixWave Thomas Pridgen: https://www.nailthemix.com/mixwave-thomas-pridgen-drum-library
- Nail The Mix, Progressive Foundry SDX: https://www.nailthemix.com/toontrack-progressive-foundry-sdx
- Nail The Mix, Steven Slate Drums 5.5: https://www.nailthemix.com/steven-slate-drums-5-5
- Nail The Mix, mixing drums: https://www.nailthemix.com/mixing-drums
- Sweetwater, advanced drum programming: https://www.sweetwater.com/insync/better-midi-grooves-advanced-drum-programming-tips-tricks/
- MusicRadar, humanising and variation: https://www.musicradar.com/tuition/tech/how-to-program-realistic-drum-parts-humanising-and-variation-607733
- MusicRadar, realistic fills: https://www.musicradar.com/tuition/tech/how-to-program-a-realistic-drum-fill-from-scratch-639156
- MusicRadar, hi-hat variations: https://www.musicradar.com/how-to/next-level-grooves-part-1-hi-hat-variations
- Native Instruments, drum programming 101: https://www.native-instruments.com/blogs/blog/drum-programming-101
- Computer Music (double kick, metal): https://www.pressreader.com/australia/computer-music/20190220/282321091267416
- Toontrack forum (double kick velocities): https://toontrack.com/?p=1891775
- Kilchenmann & Senn 2015: https://pmc.ncbi.nlm.nih.gov/articles/PMC4542135/
- Kilchenmann & Senn 2011, "Play in time, but don't play time": https://researchgate.net/publication/259051152_Play_in_time_but_don't_play_time_Analyzing_timing_profiles_in_drum_performances
- "Timing Is Everything... Or Is It?": https://www.researchgate.net/publication/344339619_Timing_Is_EverythingOr_Is_It_Effects_of_Instructed_Timing_Style_Reference_and_Pattern_on_Drum_Kit_Sound_in_Groove-Based_Performance
- Sioros et al., ISMIR 2019: https://archives.ismir.net/ismir2019/paper/000095.pdf
- Carter & von Appen, "Measuring the myth": https://tnp.mtsnys.org/assets/articles/carter-von-appen/carter-von-appen.pdf
- ZGMTH, microtiming in early funk: https://www.gmth.de/zeitschrift/artikel/1224.aspx
- Hennig et al. 2011: https://pmc.ncbi.nlm.nih.gov/articles/PMC3202537
- Räsänen et al. 2015: https://pmc.ncbi.nlm.nih.gov/articles/PMC4454559
- "Rushing or Dragging?" 2019: https://arxiv.org/pdf/1904.11752
- Gillick et al. 2019 (Groove MIDI Dataset): https://arxiv.org/pdf/1905.06118
- DrumGizmo man page: https://manpages.debian.org/bullseye/drumgizmo/drumgizmo.1.en.html
- DrumGizmo dev note on humanized timing: https://www.drumgizmo.org/wiki/doku.php?id=dev%3Ahumanized_timing
- Ardour forum, DrumGizmo latency: https://discourse.ardour.org/t/drumgizmo-latency/110139
