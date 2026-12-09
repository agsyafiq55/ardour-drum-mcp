# Mixing metal guitars

Labels: [C] consensus, [D] disagree, [O] one source, [I] inference.

## EQ

| Move | Value |
|---|---|
| High-pass | 80-120 Hz (black metal: ~80-100, up to 120); back off if palm mutes lose weight [C] |
| Low-pass | 8-12 kHz, steep (18-24 dB/oct); start at 10-12 kHz and roll down [C] |
| Mud | narrow cuts at 250-500 Hz (300-500 typical); black metal ~ −2 dB at 400 Hz. Avoid wide scoops: they thin the guitars [C] |
| Fizz | narrow cuts at 4-8 kHz (up to 10 kHz) [C] |
| Presence | 5-8 kHz; a black metal guide uses a small bell at 7 kHz [O] |
| Mid scoop | outdated: mids carry the aggression and note definition [C] |
| Palm mutes | dynamic/multiband band at ~100-250 Hz acting only on chugs [I] (no solid source) |

## Dynamics and space

- Compression: usually none; distortion already compresses [C].
- Reverb: keep it off tight rhythm guitars, or a tiny send to a short room [C]. **Black metal is the exception**: a constant hall haze is part of the sound (see `black-metal.md`).

## Doubles and panning [C]

- Double-track and pan hard left/right. Never fake a double by delaying one take (cancels in mono).
- Quad-tracking: main pair hard L/R, second pair at ~60-85% pan or lower level; some pan all four hard [D].
- Different amp/IR per pair so they don't comb-filter; less gain when stacking many takes.

## Leaving room for the vocal [C]

Dynamic EQ on the guitar bus, keyed from the lead vocal, cutting ~2-4 kHz by a few dB with a moderate ratio. It acts like constant automation but is a static setting. Through MCP: add and set the plugin; **the user must connect the vocal as its sidechain input** in Ardour (routing isn't available via MCP).

## Leads and solos

High-pass leads like a vocal, boost where the rhythm guitars are cut, about +1 dB when the rhythms drop out. Dipping or low-passing the rhythms under a solo needs automation (see `sections.md`).
