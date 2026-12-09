# Making parts and sections pop

Each move is tagged **static** (doable through MCP: plugin params, faders, sends, whole-region gain) or **automation** (the user draws it in Ardour; give them bars and dB).

## Section lifts and contrast

| Move | Value | How |
|---|---|---|
| Lift the chorus / climax | +0.5-2 dB, e.g. +1 dB on the vocal bus or mix bus [C] | automation |
| Pull verses back instead | −1 to −3 dB [C] | automation; or **static** region gain if the verse is already its own region |
| Pre-drop dip | −2 to −4 dB over the 4-8 bars before the big section, back up on the downbeat [O] | automation |
| Bigger drums in big sections | push kick/snare, more room/reverb in the chorus; Sneap automates drum reverb amount and decay [O] | automation; or **static** by writing denser drums/higher velocities in that section with `generate_drums` |
| FX contrast | more reverb in the big section, or more on verses so the chorus feels dry and close [D] | automation |
| Width | widen the big section | automation |
| Simplify | cutting the arrangement often adds more size than adding layers [O] | arrangement (drop a guitar layer, half-time drums) |

## Solos and leads

| Move | How |
|---|---|
| Dip the rhythm guitars a few dB, or low-pass them during the solo | automation |
| High-pass the lead like a vocal; boost where the rhythms are cut | **static** |
| About +1 dB on the lead when the rhythms drop out (Nail The Mix) | automation |

## Static stand-ins for automation

- **Dynamic EQ / sidechain** instead of rides: vocal-keyed guitar dip, kick-keyed bass duck (user connects the key).
- **Drums**: intensity per section through the pattern choice and velocities (crash accents, denser kicks in the climax). See the `drum-arrangement` skill.
- **Region gain** only where a region already spans the whole section. Never split audio into many pieces to fake a ramp: every split adds 64-sample fades and it flutters (verified in our first session).
- A **Master-bus fader automation line** is the right tool for fade-outs.

## Handing automation to the user

Give a short list: track, lane (fader / plugin param), bar range, start value → end value, curve. Example: "Vocal bus fader, bars 57-58: 0 → +1 dB at the chorus downbeat, back to 0 at bar 73."
