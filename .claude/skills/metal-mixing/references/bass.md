# Mixing metal bass

Labels: [C] consensus, [D] disagree, [O] one source, [I] inference.

## Split the bass in two [C]

| Track | Processing |
|---|---|
| Low (clean DI) | low-pass at ~200-300 Hz, compress heavily; keeps the low end steady and mono |
| Grit (distorted/amp) | high-pass at the same 200-250 Hz, or higher at 500 Hz-2 kHz (Joel at Nail The Mix starts ~700 Hz) |

Blend the grit up until the bass is audible on laptop speakers. In Ardour without re-routing: duplicate the bass track's region onto a second track, or use an aux send to a "Bass grit" bus with the distortion and high-pass.

Dissent [O]: Buster Odeholm distorts the low end too and keeps the kick dominant instead.

## EQ

| Move | Value |
|---|---|
| Mud | cut 200-400 Hz |
| Clank / pick | 1-2 kHz; one source boosts +4 to +6 dB at 1.5-2.5 kHz |
| Masking guitar bite | wide cut 800 Hz-1 kHz [D: some boost 800 Hz] |

## Kick vs. bass

- **EQ carving**: don't boost both at the same frequency. Example: cut the bass around the kick's peak (~80 Hz), boost the bass at 100-150 Hz instead (Shure).
- **Sidechain duck**: compress the bass 2-4 dB on kick hits; high-pass the key at 60-80 Hz. Better: multiband, ducking only the bass band below ~100 Hz (Eyal Levi). Needs the kick routed as sidechain input by the user in Ardour.
- Phase-align kick and bass (URM).
- Counterpoint [D]: SOS says you need a reason to duck; a well-EQ'd bass can coexist with the kick.
- With constant 16th double bass, the low DI track may need to sit lower or high-pass a bit higher in those sections; the kick owns the sub [I].
