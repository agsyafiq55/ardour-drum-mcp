# Mixing metal drums

Labels: [C] consensus, [D] disagree, [O] one source, [I] inference.

## Kick

| Move | Value |
|---|---|
| High-pass | 50-80 Hz; higher the faster the kick patterns (fast kicks build up low end) [C] |
| Thump | gentle boost 50-60 Hz [C] |
| Mud / box | cut 250-500 Hz, often ~330 Hz; aggressive: −5 to −8 dB at 300-500 Hz [C] |
| Click / beater | ~4 kHz, or ~8 kHz for fast double kick; others say 2-5 kHz [C/D] |
| Gate | key-triggered gating is typical; notch low ringing (e.g. a 74 Hz ring) and gate lightly [C] |
| Compression | 4:1, 5-10 ms attack vs 6:1, 10-20 ms attack, 30-50 ms release [D]; too-fast attack kills the click; fast release on double-kick parts so hits don't smear |

**Samples** (relevant here: DrumGizmo is all samples)
- The kick is the easiest drum to reinforce or replace [C]. Outside quiet sections, keep kick velocity flat for consistency (Mynett) [O].
- Common blend: ~70-80% sample + live mics for room [O]. Bogren: round-robins, and real drums for fast fills, where samples sound least natural [O].

**Blasts and fast double bass**
- 16ths at 200 bpm are 75 ms apart, at 250 bpm 60 ms [I]. The kick's **effective decay must end within ~50-70 ms** or hits blur into a rumble.
- Shorten the sample envelope rather than gating a long sample [C]. With DrumGizmo, choose a tight kit or shorten its kick samples; otherwise a gate with fast release on the kick channel.

## Snare

| Move | Value |
|---|---|
| Bottom mic | flip polarity first, then check against the kit [C]; high-pass 100-500 Hz [O] |
| Body | 150-400 Hz (boost 200-400 before the compressor) |
| Crack | 2-5 kHz |
| Snap | 5-10 kHz, after compression |
| Reverb | the snare is "the star" of a metal mix's reverb; classically a plate, EQ after the reverb [C] |
| Don't | put a de-esser on a snare (Bogren) [O] |

## Toms [C]

Gate or edit them (silence between hits). Own room or plate reverb; big "door-slam" tom hits for big moments (Sneap) [O].

## Overheads / cymbals

| Move | Value |
|---|---|
| High-pass | ~200 Hz if overheads carry the whole kit; 400-600 Hz if cymbals only; too high = brittle [C] |
| Harshness | narrow cuts in 2-5 kHz rather than a low-pass [C] |
| Crash peaks | de-esser on the overhead bus ≥ 10 kHz, gentle (too much = "papery") [O] |
| Blast wash | slightly higher overhead HPF + dynamic cut at 2-5 kHz [I]; no good source found |

## Parallel crush bus (send from all drums)

| Parameter | Value |
|---|---|
| Ratio | 4:1-10:1, or 20:1 / "all buttons" [D] |
| Attack | 0-3 ms |
| Release | ~100 ms |
| Gain reduction | 10-20 dB |
| Blend | bring up from silence, 10-30% [C] |
| Before the compressor | high-pass the bus at 100-150 Hz so the kick doesn't make it pump |

Gentler alternative: 2:1-4:1, ~0.5-0.8 ms attack, 100-300 ms release.

## Drum bus glue

About 4-5:1 (SOS example 5:1) [O], EQ before the compressor. Watch for pumping under 16th double bass; slower attack/release beats any kick EQ for punch (our own session).

## Transient shaping [O]

Snare: attack up, sustain down. Weak kick: sustain up. Shapers add peaks, so re-check levels after.

## DrumGizmo multi-out

DrumGizmo can output each drum to its own channel; route kick, snare, toms and overheads to separate tracks/buses so the moves above apply per drum. MCP can't connect ports: the user does the routing in Ardour.
