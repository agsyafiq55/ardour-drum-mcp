# Changelog

All notable changes to this project are documented here. Versions follow
[Semantic Versioning](https://semver.org/). From 0.1.0 on, entries are written by
[release-please](https://github.com/googleapis/release-please) from
[Conventional Commit](https://www.conventionalcommits.org/) messages.

## 0.1.0 (2026-12-08)

First release.

### Features

* MCP server with four tools: `song_overview`, `list_patterns`, `get_pattern` and `generate_drums` (preview first, then write)
* Ardour client that talks to Ardour's built-in MCP server: reads tracks, regions and markers, and writes one MIDI region per section to a separate "AI Drums" track
* Tempo map read from the saved `.ardour` session file, with support for songs that change tempo and time signature
* Section detection from markers, then region edges, then 8-bar blocks; tempo and meter changes always split sections
* Drum engine: text grids to exact-timed notes, crash on section starts, fills in the last bar, alternating kick feet, seeded velocity humanize
* Kit maps for DrumGizmo MuldjordKit and General MIDI, plus loading a DrumGizmo `Midimap*.xml` directly
* `.mid` to grid import for user pattern packs (`PATTERN_DIRS`)
* 31 original black metal patterns in 4/4 and 3/4: traditional, hammer, bomb and gravity blasts, skank beat, d-beat, polka, double bass, half time, and fills

### Bug Fixes

* Work around Ardour 9.8 sizing new MIDI regions with the tempo and meter from the session start, which made regions later in the song too short
* Find the session file of a copied session whose `.ardour` file was renamed
