# Changelog

All notable changes to this project are documented here. Versions follow
[Semantic Versioning](https://semver.org/). From 0.1.0 on, entries are written by
[release-please](https://github.com/googleapis/release-please) from
[Conventional Commit](https://www.conventionalcommits.org/) messages.

## [0.2.1](https://github.com/agsyafiq55/ardour-drum-mcp/compare/v0.2.0...v0.2.1) (2026-12-24)


### Bug Fixes

* match muldjord kit notes to MuldjordKit3's midimap ([17eb7fc](https://github.com/agsyafiq55/ardour-drum-mcp/commit/17eb7fc62da1304d1b5043de2a188215db289dc4))
* match muldjord kit notes to MuldjordKit3's midimap ([51672f3](https://github.com/agsyafiq55/ardour-drum-mcp/commit/51672f36db7628de3b342c950fb5e991e49e8513))

## [0.2.0](https://github.com/agsyafiq55/ardour-drum-mcp/compare/v0.1.0...v0.2.0) (2026-12-09)


### Features

* add euro blast, gallop, 6/8 and new fill patterns ([b093cdf](https://github.com/agsyafiq55/ardour-drum-mcp/commit/b093cdf70f002caba2258f449964550e171b8c64))
* humanize drums with accents, fill crescendos and per-limb drift ([18997ac](https://github.com/agsyafiq55/ardour-drum-mcp/commit/18997ace44f32e2c1c95c514a739543a3d0029cf))
* metal drum patterns, drum-arrangement and metal-mixing skills ([95d3412](https://github.com/agsyafiq55/ardour-drum-mcp/commit/95d3412f34719c81e0e030107b0f7a1808329f17))


### Bug Fixes

* play only the crash and kick on the downbeat after a fill ([63d46c4](https://github.com/agsyafiq55/ardour-drum-mcp/commit/63d46c45b8dedfb57c1ffd20df54ebaf0ad35f7c))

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
