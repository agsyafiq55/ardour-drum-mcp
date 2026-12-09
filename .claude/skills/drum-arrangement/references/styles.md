# Drum styles: what they are, where they fit

`style` is the id `list_patterns(style=...)` and `generate_drums` accept. Tempos are quarter-note bpm as Ardour shows them. "Intensity" is the section energy each style suits (see `arrangement.md`).

## Blasts (intensity: high / peak)

All blasts are fast 16th-note pulses with kick, snare and a cymbal; the variants differ in which limbs play together.

| Style | Pattern (per 8th) | Feel | Tempo | Built-ins |
|---|---|---|---|---|
| `traditional_blast` | kick and snare alternate on 16ths, cymbal with the kick | the classic second-wave blast; driving, even | 160-240 | `trad_blast_ride`, `_crash`, `_bell`, `_china_accent`, `_2bar_turn` (+ `_34`) |
| `euro_blast` | as traditional, but the cymbal plays with the snare | slightly lighter, more "lifted" top end | 160-240 | `euro_blast` (+ `_34`) |
| `hammer_blast` | kick, snare and cymbal together on every 8th | blunt, wall-like, death/war metal | 180-260 | `hammer_blast` (+ `_34`) |
| `bomb_blast` | 16th double kicks under snare + cymbal unison 8ths | heaviest blast; dense low end | 160-230 | `bomb_blast` (+ `_34`) |
| `gravity_blast` | one-hand snare roll (32nds) with kick + crash on 1 and 3 | a roar more than a beat; brief peaks | 120-200 | `gravity_blast`, `gravity_blast_2bar` |

Notes
- Blast speeds run about 180-280 bpm in 16ths; 250 is a common practical top. Above ~240, hammer or bomb blasts are more realistic than traditional ones.
- Cymbal choice per blast changes the colour more than the pattern does: ride bow (neutral), ride bell (bright, cutting; accents at velocity 110-127 for sampled kits), crash (wash, peak), china (trashy accent on 1).
- A "turn" (2-bar variation) or switching ride to bell halfway through a section keeps a long blast section alive without a new style.

## Mid-tempo drives (intensity: mid / high)

| Style | Pattern | Feel | Tempo | Built-ins |
|---|---|---|---|---|
| `skank_beat` | kick on the beat, snare on the off-8th ("thrash beat", half a blast) | punky, bouncing; thrash and black-n-roll | 140-210 | `skank_beat` (+ `_34`), `skank_beat_crash` |
| `polka` | kick every beat, snare on off-8ths, hi-hat 8ths | "oompa" drive; the hat version of the skank | 160-220 | `polka` (+ `_34`) |
| `d_beat` | kick 1, &2, 3; snare 2 and 4 | crust/punk gallop of the kick; Bathory-era drive | 140-200 | `d_beat`, `d_beat_2bar_ride` |
| `gallop` | kick 8th + two 16ths every beat, snare 2 and 4 | heavy/thrash gallop that follows a galloping riff | 100-170 | `double_bass_gallop` (+ `_34`) |
| `double_bass` | constant 16th (or triplet) kicks, snare 2 and 4 | weight without blast speed; choruses and builds, not every chorus | 100-190 | `double_bass_16ths`, `double_bass_triplets` (+ `_34`) |

## Slow and odd-meter (intensity: low / mid)

| Style | Pattern | Feel | Tempo | Built-ins |
|---|---|---|---|---|
| `half_time` | kick 1 (and &2), snare on 3 | doom, breakdowns, intros/outros; huge space | 50-120 | `half_time`, `waltz_half_time_34`, `doom_half_time_floor_tom` |
| `six_eight` | 6/8 with snare on 4 | atmospheric / folk-tinged black metal, epic marches | 60-140 | `six_eight_groove`, `six_eight_double_bass` |

## Fills (`kind=fill`, one bar, never contain a crash: the next bar's crash lands them)

| Fill | Use |
|---|---|
| `fill_snare_16ths` (+ `_34`) | simplest lead-in, any tempo |
| `fill_snare_build_32` | crescendo into a peak section (gets hard above ~180) |
| `fill_tom_run_down` (+ `_34`) | big section change, classic |
| `fill_tom_16th_triplets` (+ `_34`) | rolling, more "played" sounding run; slower tempos sound fuller |
| `fill_snare_tom_pairs` | busier run with the snare in it |
| `fill_blast_half` (+ `_34`) | stay in the blast for 2 beats, then a short run: least disruptive |
| `fill_unison_stab` | stop-time hits with the band on a riff break (3-3-4-2-2-2) |

## Choosing by tempo (4/4, rough guide)

| bpm | Low | Mid | High | Peak |
|---|---|---|---|---|
| < 100 | half_time | half_time, six_eight | double_bass (triplets) | double_bass |
| 100-150 | half_time | d_beat, gallop | double_bass 16ths | gravity_blast |
| 150-210 | skank_beat / polka | d_beat, skank | traditional / euro blast | bomb_blast |
| 210-260 | skank (half feel) | skank_beat | traditional / hammer blast | hammer_blast |

At tempos above ~200, "half feel" grooves (skank, half_time over the same riff) give contrast without changing tempo.
