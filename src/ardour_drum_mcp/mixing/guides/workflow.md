# Mix workflow, balance and loudness

Labels: [C] consensus, [D] sources disagree, [O] one source/opinion, [I] inference.

## Gain staging [C]

| Where | Target |
|---|---|
| Each track, average (RMS) | about −18 dBFS |
| Each track, peaks | −12 to −6 dBFS [D: some say ≤ −10 / −9] |
| Mix bus before the master chain | peaks about −6 to −3 dBFS |

Fix level with region gain or the plugin input before reaching for the fader, so faders sit near 0 dB with room to move.

## Static balance order

Start with faders and pans only, no plugins, to find masking early.

- Most common [C]: **drums → bass → guitars → vocals**.
- Alternative [D] (Nail The Mix): kick + snare → vocals → bass → rhythm guitars, because the vocal is the most important element.
- Andy Sneap: all drums first, then guitars, bass, vocals [O]. Jens Bogren: drums sounding good before adding samples [O].

## Bus layout [C]

```
Drums  ─┬─> Drum bus (glue) ──────────┐
        └─> Drum crush bus (parallel) ─┤
Guitars ──> Guitar bus (vocal-keyed dynamic EQ) ─┤
Bass DI + Bass grit ──> Bass bus ───────────────┼──> Master (glue, clipper?, limiter)
Vocals ──> Vocal bus ───────────────────────────┤
Sends: snare plate, vocal reverb, vocal delay ──┘
```

In Ardour: `buses_add`, then `track_add_send` from each source (sends are easier through MCP than re-routing outputs, which it can't do). A black metal producer (Kark / Necromorbus) calls the drum crush bus "close to a must" [O].

## Reference tracks [C]

Pick 1-2 commercial releases in the same subgenre and level-match them before comparing. Check on headphones and small speakers.

## Mono and low end [C]

- Keep everything below ~100-120 Hz mono (kick, bass, guitar lows) [D: one source says 100-150].
- Check the mono sum, especially with doubled guitars. Delayed copies of one take ("fake doubles") cancel in mono.

## Loudness

| Target | Value |
|---|---|
| Streaming reference | −14 LUFS-I (Spotify/YouTube ~ −13 to −15, Apple ~ −16); louder masters get turned down [C] |
| True peak | ≤ −1 dBTP; ≤ −2 dBTP if louder than −14 LUFS-I or for lossy formats [C] |
| Real metal masters | ~ −10 LUFS short-term throughout (thrash, SOS); "loud" ~ −6 LUFS-S at the loudest part, "dynamic" −9 to −11 [D] |
| Nail The Mix | −7 to −5 LUFS-I [O, the most aggressive] |
| **Suggested** [I] | **−9 to −11 LUFS-I, ≤ −1 dBTP**; louder only if the references demand it |

Measure with an EBU R128 meter on the Master (x42 EBU R128 meter, or Ardour's Loudness Analyzer via Session > Loudness Assistant, by hand).
