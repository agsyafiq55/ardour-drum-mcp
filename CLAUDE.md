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
- No region-delete tool; `session_undo` takes 2 steps per imported region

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
