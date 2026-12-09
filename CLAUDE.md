# Ardour Drum MCP

Local MCP server (Python, `mcp` 2.x `MCPServer` + `mido`) that generates MIDI drum parts for Ardour, based on the project's other tracks. Black metal is the first genre we're building and testing with; the core should stay genre-agnostic.

## Architecture
- Ardour 9.5+ has its own MCP server (`http://127.0.0.1:4820/mcp`, tool schemas in `docs/ardour-mcp-tools.json`)
- This server is an MCP *client* of Ardour (`ardour/client.py`): it reads tracks, regions and markers and writes drum regions itself. Claude never relays note data
- Claude makes the musical decisions (which pattern per section, where fills go); code produces exact-timed notes
- Most source tracks are audio, so structure comes from markers, region edges and the tempo map, not from notes
- Drum note numbers come from a kit config (`kits/*.toml` or a DrumGizmo `Midimap*.xml` via `DRUM_KIT`), never hardcoded
- Generated drums go to a separate MIDI track ("AI Drums" by default), never the user's own drum track

## Ardour quirks (verified on 9.8)
- Ardour's MCP has no tempo-map tool: the map is parsed from the saved `.ardour` file (found via `~/.config/ardour9/recent`, override with `ARDOUR_SESSION_FILE`). Songs can change tempo and meter
- The new-region import tools measure region length with the tempo/meter at the session START, not at the region. `write_notes` compensates; regions can't be extended afterwards
- One region per section, so a region never crosses a meter change
- `midi_note_get_json` exports the region's whole source, not just the visible part
- `midi_note_import_json_into_region` places events relative to the region's SOURCE start, not the region start: for a trimmed/split region add its offset (`startSourceBeats - startRegionBeats` from `midi_note_list`)
- `midi_note_edit` with `deltaBeats` has the same bug: on a region with source offset O, a note ends up at `startRegionBeats + delta - O`. Velocity-only edits are safe; for timing on trimmed regions add the offset to the delta (verified: a +2·O correction moves a misplaced note back)
- Split or copy-pasted regions share one source: editing notes in one changes every region that shows those positions
- But some copies get their own source with the SAME note IDs: a noteId is only unique per region/source, so never dedupe edits by noteId across regions; check by editing one and re-reading the others
- No region-delete tool; `session_undo` takes 2 steps per imported region
- Find regions by track + position, never by name: user edits rename them
- Fresh state: `session_quick_snapshot` (no switch) writes the current session to a new file. In it, region position is the part after `@` in `length`, routes point to playlists by `audio-playlist` ID, times are `a<superclock>` (5880/sample at 48 kHz) or `b<ticks>` (1920/quarter)
- `plugin_add_*` position isn't reliable on the Master bus: re-read the chain and address plugins by name before setting params
- Every region split adds 64-sample fades, so volume ramps made of many short pieces flutter audibly. Volume changes belong in automation (not available via MCP)
- `track_set_mute` takes `value`

## Working on a user's session
- Only on a copy; check it's the copy before every write. Measure first, log old values, read back after
- Every generated or edited drum part must pass the playability check (2 hands, 2 feet, human speeds)
- When the user flags one problem, change only that one
- Details: `docs/session-learnings.md`; planned work: `docs/roadmap.md`
- Genre and mix knowledge lives in skills: `.claude/skills/drum-arrangement` (styles, arrangement, black metal, pattern sources) and `.claude/skills/metal-mixing` (EQ/dynamics per instrument, sections, master bus, Ardour plugins). Update them, not this file, when we learn something musical

## Pattern library
- Text grids (`docs/grid-format.md`); user `.mid` packs are converted to grids
- Tools: `song_overview`, `list_patterns`, `get_pattern`, `generate_drums` (preview, then `write=True`)
- Repo ships only original patterns. User packs load via `PATTERN_DIRS`; `patterns/user/` is gitignored
- Never commit third-party/paid pack files, Lakh MIDI files, or real session/track names (test fixtures are scrubbed)

## Black metal (test genre)
- Don't mirror guitar note onsets (tremolo picking is constant 16ths/32nds). Use tempo, time signature, section boundaries, riff density, and chord-change timing instead
- Styles: blast beats (traditional, hammer, bomb, skank, gravity), d-beat, polka, double-bass runs, fills, crashes on section changes

## Repo conventions
- Conventional Commits (`feat:`, `fix:`, `docs:`, `chore:`…): release-please builds CHANGELOG.md and releases from them. Don't edit CHANGELOG.md or version numbers by hand
- Renovate handles dependency updates; CI (pytest, Python 3.11-3.13) must pass
