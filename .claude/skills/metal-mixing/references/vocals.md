# Mixing harsh, screamed and growled vocals

Labels: [C] consensus, [D] disagree, [O] one source, [I] inference.

## Chain, in order

| Stage | Value |
|---|---|
| 1. Level the phrases | region gain per phrase *before* compression [C] (`region_set_gain_db` on whole regions; don't split into tiny pieces) |
| 2. High-pass | 80-120 Hz at 18-24 dB/oct; up to 150 Hz close-miked; 60-80 Hz for chesty growls |
| 3. Corrective EQ | wide 1-2 dB cuts at 500-800 Hz (boxiness) [O] |
| 4. Compression | serial (two stages). 4-6:1 with 3-6 dB GR, vs. 20:1 with 10-15 dB GR [D] |
| 5. Harshness | dynamic EQ at 2-4 kHz [C] |
| 6. De-ess | normal sibilance 5.5-8.5 kHz; for screams move the detector to 3-5 kHz (growls 2.5-4 kHz), 3-6 dB reduction [D] |
| 7. Presence | +2-3 dB around 2 or 4 kHz; air/hiss control at 8-12 kHz [O] |
| 8. Parallel saturation | band-limited distortion on a send/bus, blended under the dry vocal. Too much drive makes the vocal *smaller* [C] |

## Thickness

A quieter copy delayed ~10 ms for width [O]. Real double takes beat fake doubles.

## Placement [C]

Not on top like a pop vocal; it sits **in** the guitar wall, not buried. The vocal-keyed dynamic EQ on the guitar bus (see `guitars.md`) does most of the work statically.

## Space

| Style | Approach |
|---|---|
| Most metal screams | less reverb; short room or plate, plus slapback or tempo-synced delay. Longer tails thrown into the gaps between phrases (needs automation) |
| Pre-delay | 30-80 ms keeps the attack in front of the tail |
| Black metal | atmosphere beats intelligibility: a long hall or a "distant", high-passed vocal is a valid choice [D by genre] |

## Making the vocal pop (static moves first)

1. Phrase levels even (region gain) → compressor needs less work.
2. Vocal-keyed dip on the guitar bus at 2-4 kHz.
3. Parallel saturation for presence without level.
4. Only then a fader move (+0.5-1 dB), and section rides by automation (`sections.md`).
