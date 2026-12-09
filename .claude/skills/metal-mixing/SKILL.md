---
name: metal-mixing
description: Mix advice and mix moves for metal songs in Ardour (black metal first) - balance, gain staging, EQ, compression, reverb/delay for drums, guitars, bass and harsh vocals, making a part or section stand out, master bus and loudness. Use when the user asks how to mix, EQ, compress, balance, glue, make something punchier/louder/clearer/pop, or wants plugin settings applied through Ardour's MCP tools.
---

# Metal mixing

Advice is backed by the reference files below (numbers from engineers' articles and interviews; disagreements are marked [D], single-source opinions [O]). Numbers are **starting points**: always listen/measure and adjust.

## Workflow

1. **Measure first.** `tracks_list`, `track_get_info` (plugins, sends), `track_get_fader`, and `plugin_get_description` for each plugin. Note the current values.
2. **Snapshot before changing**, always log the old values in the chat. Mixer scenes help with A/B and rollback, but `session_store_mixer_scene(index)` **overwrites** whatever is in that slot and nothing lists which slots are used. So: ask the user once which slot is free for AI snapshots, use only that slot for the whole session, say which slot you wrote, and never store to any other index. If they don't want a slot used, the logged values are the rollback.
3. **Diagnose in words** before touching anything: what's masking what, in which section, which frequency range. Ask the user which reference record or "raw vs polished" they want if unclear.
4. **Propose** a short list (track, plugin, parameter, old → new, why). Apply only after the user agrees.
5. **Apply by name:** find plugins by name in the re-read chain (insert positions aren't reliable, especially on the Master bus), get parameter ids from `plugin_get_description`, set with `plugin_set_parameter_by_control_value`.
6. **Read back** every value and report. One change per flagged problem.

## What the MCP can and can't do

| Can (static) | Can't (tell the user to do it in Ardour) |
|---|---|
| fader dB, pan, mute/solo | automation (fader rides, section lifts, FX throws, swells) |
| add/remove/enable/reorder plugins, set parameters | sidechain input routing (kick→bass duck, vocal-keyed guitar EQ need the user to connect the key) |
| add buses and aux sends, send levels | region fades, combining regions |
| region gain (whole region), normalize | moment-by-moment volume via splits (every split adds 64-sample fades: it flutters) |

When a request needs automation, give the exact moves (bars, dB, which lane) for the user to draw, or a static alternative (dynamic EQ, compressor, region gain on a region that already spans the section).

## Read these when needed

| When | Read |
|---|---|
| Starting a mix, gain staging, bus layout, loudness targets | `references/workflow.md` |
| Kick, snare, toms, cymbals, drum bus, parallel crush, blasts | `references/drums.md` |
| Rhythm/lead guitars, mud, fizz, doubles | `references/guitars.md` |
| Bass audibility, kick/bass conflict | `references/bass.md` |
| Harsh, screamed or growled vocals | `references/vocals.md` |
| "Make X pop", a section should hit harder, solos | `references/sections.md` |
| Master chain, limiter, pumping, LUFS | `references/master-bus.md` |
| Black metal aesthetic (raw vs polished) | `references/black-metal.md` |
| Which Ardour/LV2 plugin does the job | `references/ardour-plugins.md` |
| Citing sources | `references/sources.md` |

## Hard rules

- Only on a session copy; check it's the copy before every write.
- Never stack big boosts: cut first, boost ≤ 3 dB unless there's a reason.
- After any change to drums or the master chain, check fast double-bass and blast sections for pumping.
