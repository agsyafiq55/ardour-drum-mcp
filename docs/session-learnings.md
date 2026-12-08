# What we learned from a real editing session

Notes from the first long session using this server and Ardour's own MCP server. The test session was a project of a black metal song (worked on as a copy, never the original), with audio guitars/bass/vocals, a MIDI drum track feeding DrumGizmo, three tempo/meter segments (3/4 @120, 4/4 @160, 4/4 @130) and about 140 bars.

## What worked

- **Server talks to Ardour directly.** Reading tracks, regions and markers and writing notes from Python kept large note lists out of the conversation. Thousands of notes moved per edit without problems.
- **Tempo map from the session file.** Ardour's MCP only reports the first tempo. Parsing `<TempoMap>` from the `.ardour` file gave the full map, and every region landed on the right bar across meter changes.
- **One region per section.** Writing each section as its own region (in its own time signature) avoided every meter-change problem and made later per-section edits easy.
- **Section markers.** Placing section markers from where audio regions start and stop (vocals entering, drums changing, tempo changes) gave much better sections than region edges alone.
- **A playability checker.** A small check (at most 2 hand hits and 2 feet at once; a hand no faster than ~90 ms per stroke; kicks no faster than ~85 ms) caught every "inhuman" idea before it was written, including subtle ones: crash + china right after a fill, or a triplet fill ending too close to a double-crash downbeat.
- **Humanizing in place.** Small per-limb timing offsets (kick ±2 ms, snare ±3, toms ±3.5, cymbals ±4), a slow velocity drift per phrase and a slightly stronger lead foot made the drums sound played rather than programmed. Flam pairs must be excluded from timing jitter.
- **Reading audio directly.** Ardour's MCP only analyses whole regions. Reading the session's WAV files (32-bit float) per bar or per 20 ms found the real problems: guitars chopped mid-chord at a region end, a held scream sitting on the wrong (unprocessed, panned) track, and ~50 s of noise between vocal phrases.
- **Rollback logs.** Logging every old value (velocities, gains, plugin parameters, splits, moved regions) before each change made every mistake recoverable.
- **Always reading back.** Every write was followed by re-reading from Ardour (note counts, positions, gains, parameter values). That is how each of the bugs below was caught.

## Drum-writing lessons

The test session was a project of a black metal song, so some of these are genre-specific.

- Drums must be **playable by a human**: no 32nd-note kick bursts, no kick-doubled 32nd rolls. 16th double bass at 130-160 bpm is fine, but not as a constant layer under choruses.
- **Verses stay blast beats with the cymbal on every 8th** (with the kick). Use one cymbal colour per half verse (hi-hat, then ride bell), not a new cymbal every 4 bars, and no half-time cymbal patterns over a blast.
- **No fills that cut into the middle of a blast bar.** A full-bar fill at a real transition is fine.
- After a fill, the next downbeat gets **a crash only** (one hand is still coming off the toms).
- Velocity matters with sampled kits: a ride bell at velocity ~90 triggers DrumGizmo's soft samples and sounds weak. Accents need 110-127.

## Ardour MCP behaviour we had to work around

All verified on Ardour 9.8. The short list for coding is in [CLAUDE.md](../CLAUDE.md); this is the longer story.

- **New region length** is computed with the tempo/meter at the session start, not where the region sits. Fixed in `write_notes` by sending a compensated sample length.
- **Trimmed or split MIDI regions:** `midi_note_import_json_into_region` places notes relative to the region's *source* start, and `midi_note_edit` with `deltaBeats` lands notes at `regionBeats + delta - offset`. Both moved notes 8 bars early once. Velocity-only edits are safe.
- **Shared sources:** copy-pasted loops share one source, so editing one copy edits all of them. To vary sections, write each section as a new region and move the originals to a silent backup track. Some copies instead get *their own* source that reuses the same note IDs, so note IDs are not unique across regions.
- **Plugin insert position on the Master bus** did not match the requested index (a limiter meant for the end went first). Always re-read the chain and look plugins up by name before setting parameters.
- **Region splits make tiny dips.** Every split gives both pieces a 64-sample fade, so a volume change built from many short pieces audibly flutters. Splicing is fine for a few cuts, not for volume ramps.
- **No tools for** deleting regions or tracks, merging regions, region fades, automation, moving the session range, port/sidechain routing, or loading a plugin's internal state (for example DrumGizmo's kit). See [roadmap.md](roadmap.md).
- **The saved session file goes stale.** `session_quick_snapshot` (without switching) writes the *current* state to a new file, which is the reliable way to read region source offsets. In that file a region's position is the part after `@` in `length` (`<duration>@<position>`), routes point to playlists by `audio-playlist` ID, and times are `a<superclock>` (5880 per sample at 48 kHz) or `b<ticks>` (1920 per quarter).
- **Region names change** whenever the user edits (splits, copies, re-takes). Find regions by position and track, not by name.
- `track_set_mute` takes `value`, not `muted`, and the new state can take a moment to show up in `track_get_info`.

## Mixing through MCP: what it can and can't do

- **Can:** set faders and pans, add plugins, set plugin parameters by label (with read-back), add buses and aux sends, set static region gain.
- **Can't:** draw automation, region fades or sidechain routing. Two attempts at drum "emphasis" by splitting the guitars and stepping their gain down sounded obvious. Moment-by-moment volume changes belong in Ardour's automation lanes. A stepped fade-out had the same problem. A Master-bus fader automation line does it properly.
- The **master chain decides punch.** A master compressor with a fast attack and a limiter with a 25 ms release flattened the kick and caused audible pumping ("helicopter" guitars) under 16th double bass. Slower attack and release on the master did more for the drums than any kick EQ.

## Working on someone's song: process rules we settled on

1. Work only on a **copy** of the session and check it's the copy before every write (for example, a marker that exists only there).
2. **Measure first** (levels, notes, settings), change second, **read back** third.
3. **Log every old value** before changing it.
4. When the user flags **one** problem, fix that one, not every similar change.
5. Things the user deletes or rearranges are intentional until they say otherwise. Re-list regions before each step instead of assuming the earlier layout.
