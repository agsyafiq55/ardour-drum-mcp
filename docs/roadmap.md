# Roadmap

What to add to this server, based on the first real editing session ([session-learnings.md](session-learnings.md)). Most of these were done by hand-written scripts during that session; the job now is to turn them into tested code and MCP tools.

## 1. Make what we already do safe (highest priority)

- **Region-offset-aware note helpers** in `ardour/client.py`:
  - `replace_region_notes(region, notes)`: delete the visible notes and import new ones, adding the source offset.
  - `set_velocities(region, {noteId: v})`
  - `shift_notes(region, {noteId: delta})`: adds the offset Ardour gets wrong.

  Every caller then gets the trimmed/split-region fixes for free. Unit-test them against the recorded quirks.
- **Find regions by track + position, never by name.** User edits rename regions all the time.
- **Shared-source detection:** report which regions share a source (copy-pasted loops) before editing, and offer to "unshare" sections (write each section as its own region, move the originals to a silent backup track).
- **Built-in rollback journal:** every write tool records old values (notes, velocities, gains, plugin params, moved/split regions), plus an `undo_last` tool that replays it.
- **Session guard:** refuse to write unless the open session matches an allow-list (marker, snapshot name or path), so the original project is never touched by mistake.
- **Read back after every write** and return a short diff (notes expected vs present, positions, gains) in the tool result.
- **Fresh session state:** read the tempo map and region offsets from a `session_quick_snapshot` instead of the last saved `.ardour` file. That removes the "save before asking" rule. Delete the snapshot afterwards.

## 2. Better drums

- **Playability checker in the engine** (`engine/playability.py`): limbs and speed limits (2 hands, 2 feet, ~90 ms per hand stroke, ~85 ms between kicks), with "after a fill, crash only on the downbeat". `generate_drums` refuses or repairs anything unplayable.
- **Humanize statistics from the Groove MIDI Dataset** (CC BY 4.0, no metal but real drummers): per-limb timing and velocity spread to drive humanize. Ship derived numbers only, credited in the README. See [pattern-sources.md](../.claude/skills/drum-arrangement/references/pattern-sources.md).
- **Humanize in the engine** (research and numbers: [velocity-humanize.md](../.claude/skills/drum-arrangement/references/velocity-humanize.md)). Today `humanize` is uniform random ±N velocity per note and no timing; listeners prefer correlated fluctuations over that kind of white noise. Replace it with:
  - an accent profile: phrase-start and on-beat accents, off-beat cymbals softer, fills crescendo into the crash
  - hand/foot alternation (lead limb a few velocity steps louder; flat kick as an option for a modern sound)
  - a speed-dependent drop on fast snare/kick runs (like DrumGizmo's velocity attack/release), with a ~110 floor on ride bell and china
  - per-limb timing as a slow random walk (AR(1)) plus small jitter: kick ±2 ms, snare ±3, toms ±3.5, cymbals ±4, capped at ~10-15% of the step
  - deterministic with `seed`; flams excluded. Expose it on `generate_drums`, plus a `humanize_region` tool for existing parts.
- **Fill generators instead of fixed fill grids:** tom cascade, 16th-triplet runs, snare builds, unison stabs, flams, choked crash, "big flam ending", "build from silence". Parameterised by length, density and intensity, all passing the playability check.
- **Section rules / style presets:** for example "verse = blast, one cymbal colour per half, crash only on the first downbeat, no split-bar fills", or "chorus = no continuous double bass". Then Claude can ask for a section by intent.
- **Edit an existing drum part** (`vary_drums`): read the user's own loops, keep their riff-synced hits, and add fills, crash landings and dynamics per section. This was most of the work in the session.
- **Grid format additions:** lanes for cross-stick, choked crash and splash; a flam cell (for example `f`); more velocity levels than `x`/`X`/`g`.
- **Kits:**
  - add `kits/crocell.toml` (DrumGizmo CrocellKit, including choked crash 56/75 and rim 37/40)
  - auto-detect the kit by decoding the DrumGizmo plugin state (base64 config with `drumkitfile`/`midimapfile`) from the session
  - warn when the target track has no instrument plugin (a generated track was silent because of this)
- **Write to an existing track** as a first-class option (e.g. the session's own drum track), never overwriting existing regions without a backup.

## 3. Song analysis

- **Audio analysis module:**
  - per-bar and per-20 ms levels from the session's WAV files (handling `a`/`b` time formats and `length@position`)
  - silent stretches
  - region ends that chop a sounding note
  - clips sitting on the wrong track (source file name vs track name)
  - loudness per track for mix balance

  Put a summary in `song_overview`.
- **Structure from audio + regions:** suggest section markers where instruments enter or stop (this worked well done by hand).
- **Meter/tempo checks:** warn when the saved tempo map disagrees with Ardour's live positions (exists) and when tracks run past the session end marker.

## 4. Mixing helpers (optional, keep small)

- `set_plugin_params(track, plugin_name, {label: value})` with read-back. Looking plugins up by name avoids Ardour's insert-position surprise. The metal-mixing skill ([ardour-plugins.md](../.claude/skills/metal-mixing/references/ardour-plugins.md)) already describes the manual version of this.
- `mix_snapshot` / `mix_restore`: faders, pans and plugin params, as a quick A/B and rollback.
- Clean audio edits that are safe through MCP: remove silence between phrases (split + move to a muted holding track), short fade-outs at chopped region ends. Leave volume ramps and emphasis to automation.

## 5. Tests and docs

- Fixtures (scrubbed) for every quirk above, so the helpers are tested without Ardour running.
- A live smoke test that writes to a throwaway session and checks every quirk is still present (so we notice when Ardour fixes one).
- A README section on recommended Ardour setup (DrumGizmo multi-out routing, master chain that doesn't pump).

## Missing from Ardour's MCP server (worth reporting upstream)

These blocked or complicated real work; the workarounds are in [session-learnings.md](session-learnings.md).

| Missing | Why it matters |
|---|---|
| Delete region / delete track | Leftovers had to be parked on muted "delete me" tracks |
| Combine/merge regions, region fades | Splits leave 64-sample dips; no way to fade a chopped ending properly |
| Automation read/write (fader, plugin params) | The only clean way to do fades and moment-by-moment emphasis |
| Set session start/end range | Exports cut off songs that grew past the end marker |
| Tempo map / meter read & write | Has to be parsed from the session file |
| Port connections and sidechain inputs | Can't route a new drum track like the others, or set up sidechain ducking |
| Plugin state (e.g. load a DrumGizmo kit) | A new track can't get a working kit |
| Region mute, region layer/opacity | Needed for non-destructive alternatives |
| Bug: region length computed at session-start tempo | New regions came out the wrong length |
| Bug: source offset ignored in `midi_note_import_json_into_region` and `midi_note_edit` `deltaBeats` | Notes landed 8 bars early in split regions |
| Bug: `plugin_add_*` position on the Master bus | The plugin landed at a different index than requested |
