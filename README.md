# Ardour Drum MCP

[![Latest tag](https://img.shields.io/github/v/tag/agsyafiq55/ardour-drum-mcp?sort=semver&label=tag)](https://github.com/agsyafiq55/ardour-drum-mcp/tags)
[![Release](https://img.shields.io/github/v/release/agsyafiq55/ardour-drum-mcp?sort=semver)](https://github.com/agsyafiq55/ardour-drum-mcp/releases/latest)
[![CI](https://github.com/agsyafiq55/ardour-drum-mcp/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/agsyafiq55/ardour-drum-mcp/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/github/license/agsyafiq55/ardour-drum-mcp)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue?logo=python&logoColor=white)](pyproject.toml)
[![MCP](https://img.shields.io/badge/MCP-server-8A2BE2)](https://modelcontextprotocol.io)
[![Ardour](https://img.shields.io/badge/Ardour-9.5%2B-orange)](https://ardour.org)
[![Conventional Commits](https://img.shields.io/badge/Conventional%20Commits-1.0.0-fe5196?logo=conventionalcommits&logoColor=white)](https://www.conventionalcommits.org)
[![Renovate](https://img.shields.io/badge/renovate-enabled-brightgreen?logo=renovatebot)](https://docs.renovatebot.com)
[![Last commit](https://img.shields.io/github/last-commit/agsyafiq55/ardour-drum-mcp)](https://github.com/agsyafiq55/ardour-drum-mcp/commits/main)
[![Issues](https://img.shields.io/github/issues/agsyafiq55/ardour-drum-mcp)](https://github.com/agsyafiq55/ardour-drum-mcp/issues)

A local [MCP](https://modelcontextprotocol.io) server that writes MIDI drum parts into [Ardour](https://ardour.org), based on your song's structure. You ask Claude something like *"add black metal drums to this song"*. Claude reads the song, picks a beat for each section, shows you a preview, and writes the drums onto a new MIDI track.

Black metal is the first genre. Everything else in the code is genre-agnostic.

> **Status:** v0.1, experimental. Tested with Ardour 9.8 on Linux, with Claude Code.

## How it works

```
You ──> Claude ──> ardour-drum-mcp (this repo) ──> Ardour's built-in MCP server
                    │  reads: tempo map, markers, tracks, regions
                    │  picks: patterns per section (Claude decides, code times the notes)
                    └  writes: one MIDI region per section on an "AI Drums" track
```

- Works with **audio** tracks: song structure comes from markers, where regions start and end, and tempo/time-signature changes. It doesn't need MIDI guitars.
- Songs can change tempo and time signature. A 3/4 section gets 3/4 patterns.
- Your own tracks are never edited. New drums go on a separate track ("AI Drums" by default).

## Requirements

- **Ardour 9.5+** with its MCP server (Preferences > Control Surfaces > *MCP HTTP Server*)
- **Python 3.11+**
- **Claude Code** or **Claude Desktop**
- A drum plugin on the drum track. The default note map is for [DrumGizmo](https://drumgizmo.org) with **MuldjordKit**; General MIDI is built in too.

## Install

```sh
git clone https://github.com/agsyafiq55/ardour-drum-mcp.git
cd ardour-drum-mcp
python3 -m venv .venv
.venv/bin/pip install -e .
```

## Setup

1. **Turn on Ardour's MCP server:** Preferences > Control Surfaces > enable *MCP HTTP Server (Experimental)*. It listens on `http://127.0.0.1:4820/mcp`.
2. **Connect both servers to Claude Code:**

   ```sh
   claude mcp add ardour --transport http http://127.0.0.1:4820/mcp
   claude mcp add drums -- /full/path/to/ardour-drum-mcp/.venv/bin/python -m ardour_drum_mcp
   ```

   Adding the `ardour` server too lets Claude do other things in the session, such as adding a plugin to the new track.

   **Claude Desktop** (`claude_desktop_config.json`):

   ```json
   {
     "mcpServers": {
       "drums": {
         "command": "/full/path/to/ardour-drum-mcp/.venv/bin/python",
         "args": ["-m", "ardour_drum_mcp"]
       }
     }
   }
   ```

3. Open your session in Ardour and **save it** (the tempo map is read from the saved file).

## Usage

Ask Claude in plain words, for example:

- *"Look at my song and suggest drums for each section."*
- *"Black metal drums for the whole song: blast beats in the verses, a fill before every section change, half time in the breakdown."*
- *"Only bars 1–21: skank beat, with a fill at the end."*

Claude follows this flow:

1. `song_overview`: tempo map, markers, tracks and suggested sections
2. `list_patterns` / `get_pattern`: choose a pattern for each section, in that section's time signature
3. `generate_drums` with `write=false`: a preview you can check
4. `generate_drums` with `write=true`: writes after you say yes

Then put your drum plugin (e.g. DrumGizmo) on the "AI Drums" track, if it's new, and press play.

**Tips**
- Add markers (Intro, Verse, Chorus…) in Ardour. Sections follow them, and they're much better than guesses from region edges.
- Save the session after changing tempo or time signature. The server reads the saved tempo map and warns you if it doesn't match Ardour.
- Drums are humanized by default: accents on beats and phrase starts, fills that grow into the crash, softer fast runs, and a slow per-limb drift in velocity and timing (a few ms). Ask for "tighter" or "looser" (`humanize`, 0-40, default 6), or a steady modern kick (`flat_kick`). Turn DrumGizmo's own timing humanizer off so the timing isn't humanized twice; it also adds latency.

## Configuration

All optional, set as environment variables (for Claude Code: `claude mcp add drums -e NAME=value -- ...`).

| Variable | Default | What it does |
|---|---|---|
| `ARDOUR_MCP_URL` | `http://127.0.0.1:4820/mcp` | Where Ardour's MCP server is |
| `ARDOUR_SESSION_FILE` | found via Ardour's recent sessions | Path to the `.ardour` file, if it can't be found automatically |
| `DRUM_KIT` | `muldjord` | `muldjord`, `gm`, a path to a kit `.toml`, or a DrumGizmo `Midimap*.xml` |
| `PATTERN_DIRS` | none | Extra pattern folders (`:`-separated; `;` on Windows). A `patterns/user/` folder in the server's working directory is also loaded |

## Drum kits

Each drum lane (kick, snare, hi-hat, ride, crashes, china, toms) maps to MIDI note numbers in a kit file. Kits are in `src/ardour_drum_mcp/kits/`:

- `muldjord.toml`: DrumGizmo MuldjordKit. The kick alternates between two notes (right/left foot) for double bass.
- `gm.toml`: General MIDI

If your kit's numbers differ, point `DRUM_KIT` at the kit's own DrumGizmo `Midimap*.xml` and it's read directly. Or copy a `.toml` and edit it.

## Patterns

Patterns are small text grids, one line per drum ([format](docs/grid-format.md)):

```
id: trad_blast_ride
style: traditional_blast
bpm: 160-240
K: x.x.|x.x.|x.x.|x.x.
S: .x.x|.x.x|.x.x|.x.x
R: x.x.|x.x.|x.x.|x.x.
```

**Built in (all original, MIT):**

| Meter | Grooves | Fills |
|---|---|---|
| 4/4 | traditional (ride, crash, bell, china accent), euro, hammer, bomb and gravity blasts, skank beat (ride, crash), d-beat, polka, double bass (16ths, triplets), gallop, half time (crash, doom floor tom) | snare 16ths, tom run, half blast, 32nd snare build, 16th-triplet tom run, snare-tom pairs, unison stabs |
| 3/4 | traditional (ride, crash, bell), euro, hammer and bomb blasts, skank beat, polka, double bass, gallop, waltz half time | snare 16ths, tom run, half blast, 16th-triplet tom run |
| 6/8 | ride groove, double-bass march | |

**Bring your own:** put `.txt` grids or `.mid` files in a folder and add it to `PATTERN_DIRS`. MIDI files are converted to grids automatically. Some packs that work well:

- Free: Omegastation teasers on Gumroad: [Old School Black Metal](https://omegastation.gumroad.com/l/lmufuy), [quantized + humanized](https://omegastation.gumroad.com/l/dgrfz), [Doom Metal](https://omegastation.gumroad.com/l/wyiyl)
- Paid: Omegastation full black metal pack, It Might Get Loud *Black Metal Essentials*, Toontrack *Black Metal MIDI*

Pattern packs keep their own licenses. Don't commit them to this repo.

## Skills (Claude Code)

When you use Claude Code in this repo, two skills load on demand:

- **drum-arrangement**: which groove style fits a tempo and section, fills and crashes, black metal rules, and where to find more patterns (with licenses).
- **metal-mixing**: balance, EQ, compression and reverb for drums, guitars, bass and harsh vocals, making sections stand out, master bus and loudness, and which Ardour plugins to use. It knows what Ardour's MCP can't do (automation, sidechain routing) and tells you what to set by hand.

Call them directly with `/drum-arrangement` or `/metal-mixing`, or just ask ("how should I EQ these screams?").

## Known limitations

- The tempo map comes from the **saved** session file (Ardour's MCP server doesn't expose it), so save after tempo changes.
- Structure comes from markers and region positions. The audio itself isn't analysed yet (planned).
- Ardour's MCP server has no "delete region" tool. To remove generated drums, use Undo in Ardour (two steps per region) or delete them by hand.
- A new MIDI track has no instrument: put a drum plugin (e.g. DrumGizmo with your kit) on it and route it like your other drum tracks, or it stays silent.
- Ardour's MCP can't write automation, so fades and moment-by-moment volume changes should be drawn in Ardour.
- Ardour quirks this project works around are listed in [CLAUDE.md](CLAUDE.md#ardour-quirks-verified-on-98).

Lessons from a full real-song session are in [docs/session-learnings.md](docs/session-learnings.md), and planned work is in [docs/roadmap.md](docs/roadmap.md).

## Development

```sh
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
```

```
src/ardour_drum_mcp/
  server.py      MCP tools
  ardour/        client for Ardour's MCP server, tempo map, timing
  analysis/      section detection
  engine/        grid parser, note rendering, .mid import
  kits/          drum note maps
  patterns/      pattern library + built-in grids
scripts/         live smoke test and Ardour tool dump (need Ardour running)
```

- Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/) (`feat: …`, `fix: …`, `docs: …`). [release-please](https://github.com/googleapis/release-please) uses them to write the [changelog](CHANGELOG.md) and cut releases.
- Dependency updates come from [Renovate](https://docs.renovatebot.com/). Minor and patch updates merge automatically when CI passes.
- Test fixtures must not contain real session or track names.

## License

[MIT](LICENSE)
