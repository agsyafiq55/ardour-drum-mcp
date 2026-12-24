# Ardour Drum MCP

[![Release](https://img.shields.io/github/v/release/agsyafiq55/ardour-drum-mcp?sort=semver)](https://github.com/agsyafiq55/ardour-drum-mcp/releases/latest)
[![CI](https://github.com/agsyafiq55/ardour-drum-mcp/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/agsyafiq55/ardour-drum-mcp/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/github/license/agsyafiq55/ardour-drum-mcp)](LICENSE)

A local [MCP](https://modelcontextprotocol.io) server that writes MIDI drum parts into [Ardour](https://ardour.org), based on your song's structure, and [checks and improves the mix](#check-and-improve-a-mix). You ask Claude something like *"add black metal drums to this song"*. Claude reads the song, picks a beat for each section, shows you a preview, and writes the drums onto a separate MIDI track.

Black metal is the first genre with its own patterns and rules. The rest of the code works for any genre.

This project is experimental. It has been tested with Ardour 9.8 on Linux, with Claude Code.

## How it works

```
You ──> Claude ──> ardour-drum-mcp (this repo) ──> Ardour's built-in MCP server
                    │  reads: tempo map, markers, tracks, regions
                    │  picks: patterns per section (Claude decides, code times the notes)
                    └  writes: one MIDI region per section on an "AI Drums" track
```

- It works with audio tracks, so you don't need MIDI guitars. It finds the song structure from markers, region edges, and tempo and time signature changes.
- Songs can change tempo and time signature. A 3/4 section gets 3/4 patterns.
- New drums go on a separate track ("AI Drums" by default), not on your own drum track.

## Requirements

- Ardour 9.5+ with its MCP server (Preferences > Control Surfaces > *MCP HTTP Server*)
- Python 3.11+
- Claude Code or Claude Desktop
- A drum plugin on the drum track. The default note map is for [DrumGizmo](https://drumgizmo.org) with MuldjordKit3. A General MIDI map is built in too.

## Install

```sh
git clone https://github.com/agsyafiq55/ardour-drum-mcp.git
cd ardour-drum-mcp
python3 -m venv .venv
.venv/bin/pip install -e .
```

## Setup

1. Turn on Ardour's MCP server: Preferences > Control Surfaces > enable *MCP HTTP Server (Experimental)*. It listens on `http://127.0.0.1:4820/mcp`.
2. Connect both servers to Claude Code:

   ```sh
   claude mcp add ardour --transport http http://127.0.0.1:4820/mcp
   claude mcp add drums -- /full/path/to/ardour-drum-mcp/.venv/bin/python -m ardour_drum_mcp
   ```

   Adding the `ardour` server too lets Claude do other things in the session, such as adding a plugin to the new track.

   For Claude Desktop (`claude_desktop_config.json`):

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

3. Open your session in Ardour and save it. The server reads the tempo map from the saved file.

## Usage

Ask Claude in plain words, for example:

- *"Look at my song and suggest drums for each section."*
- *"Black metal drums for the whole song: blast beats in the verses, a fill before every section change, half time in the breakdown."*
- *"Only bars 1 to 21: skank beat, with a fill at the end."*

Claude then calls these tools in order:

1. `song_overview`: tempo map, markers, tracks and suggested sections
2. `list_patterns` / `get_pattern`: choose a pattern for each section, in that section's time signature
3. `generate_drums` with `write=false`: a preview you can check
4. `generate_drums` with `write=true`: writes after you say yes

If the "AI Drums" track is new, put your drum plugin (e.g. DrumGizmo) on it and route it like your other drum tracks. It stays silent until you do. Then press play.

### Tips

- Add markers (Intro, Verse, Chorus) in Ardour. Sections follow them. Without markers, the server guesses sections from region edges.
- Save the session after changing tempo or time signature. The server warns you if the saved tempo map doesn't match Ardour.
- Drums are humanized by default. Beats and phrase starts are accented, fills get louder towards the crash, and fast runs are softer. Each limb also drifts slowly in velocity and by a few milliseconds in timing. Ask for "tighter" or "looser" (`humanize`, 0-40, default 6), or a steady modern kick (`flat_kick`). Turn off DrumGizmo's own timing humanizer, or the timing is humanized twice. It also adds latency.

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

- `muldjord.toml`: DrumGizmo MuldjordKit3. The kick alternates between two notes (right/left foot) for double bass.
- `gm.toml`: General MIDI

If your kit's numbers differ, point `DRUM_KIT` at the kit's own DrumGizmo `Midimap*.xml`. Or copy a `.toml` and edit it.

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

### Built in

These are all original and MIT licensed.

| Meter | Grooves | Fills |
|---|---|---|
| 4/4 | traditional (ride, crash, bell, china accent), euro, hammer, bomb and gravity blasts, skank beat (ride, crash), d-beat, polka, double bass (16ths, triplets), gallop, half time (crash, doom floor tom) | snare 16ths, tom run, half blast, 32nd snare build, 16th-triplet tom run, snare-tom pairs, unison stabs |
| 3/4 | traditional (ride, crash, bell), euro, hammer and bomb blasts, skank beat, polka, double bass, gallop, waltz half time | snare 16ths, tom run, half blast, 16th-triplet tom run |
| 6/8 | ride groove, double-bass march | |

### Bring your own

Put `.txt` grids or `.mid` files in a folder and add it to `PATTERN_DIRS`. The server converts MIDI files to grids. Some packs to try:

- Free: Omegastation teasers on Gumroad: [Old School Black Metal](https://omegastation.gumroad.com/l/lmufuy), [quantized + humanized](https://omegastation.gumroad.com/l/dgrfz), [Doom Metal](https://omegastation.gumroad.com/l/wyiyl)
- Paid: Omegastation full black metal pack, It Might Get Loud *Black Metal Essentials*, Toontrack *Black Metal MIDI*

Pattern packs keep their own licenses. Don't commit them to this repo.

## Check and improve a mix

Ask for example: *"Check my mix and fix the biggest problems. It should sound close to ~/Music/reference.flac."*

An LLM can't hear audio, so the server renders the song and measures it:

| Tool | What it does |
|---|---|
| `check_mix` | Renders the song, or a few bars, and reports loudness, peaks, tone, stereo, buried groups, groups that fight in the same range, and what changed since the last check. It can compare with a reference song. |
| `mixer_overview` | Lists every fader, pan, send, plugin and setting |
| `apply_mix` | Previews changes, then makes them. Reads each one back, and puts the whole batch back if one fails. |
| `undo_mix` | Puts back the last batch of changes. Leaves settings alone that you've changed by hand since. |
| `mixing_guide` | The mixing workflow and advice per instrument, for any MCP app |
| `mark_mix_copy` | Allows changes in a session folder, once you've said that it's a copy |

Good to know:

- **Work on a copy.** `apply_mix` refuses to change a session until you've confirmed that it's a copy. `check_mix` never changes your session. It reads the newest saved version, so save in Ardour first. If you have an older snapshot open, say which one. `apply_mix` saves the copy after each batch.
- It needs `ardour9-export`, which is installed with Ardour. If it isn't on your PATH, set `ARDOUR_EXPORT_TOOL`, or export the song yourself and pass the file as `audio_file`.
- The first check is the slowest. Drum plugins are rendered once and kept in `~/.cache/ardour-drum-mcp` until their notes or settings change. Those files can take hundreds of MB.
- A large DrumGizmo kit can need about 9 GB of free memory during that first render.
- Measuring finds faults and shows whether a change helped. It can't tell whether a mix is exciting, so listen before you call it done.

## Skills (Claude Code)

When you use Claude Code in this repo, two skills load on demand:

- `drum-arrangement`: which groove style fits a tempo and section, fills and crashes, black metal rules, and where to find more patterns (with licenses).
- `metal-mixing`: points Claude to the mixing tools and guides below.

Call them directly with `/drum-arrangement` or `/metal-mixing`, or just ask ("how should I EQ these screams?").

## Known limitations

- Song structure comes from markers and region positions, not from the audio.
- Ardour's MCP server has no "delete region" tool. To remove generated drums, use Undo in Ardour (two steps per region) or delete them by hand.
- Ardour's MCP can't write automation, so fades and moment-by-moment volume changes should be drawn in Ardour.

See also the [Ardour quirks](CLAUDE.md#ardour-quirks-verified-on-98) this project works around, [lessons from a full song](docs/session-learnings.md), and the [roadmap](docs/roadmap.md).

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
  mixing/        rendering, measuring, mixer changes, mixing guides
scripts/         live smoke test and Ardour tool dump (need Ardour running)
```

- Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:`). [release-please](https://github.com/googleapis/release-please) uses them to write the [changelog](CHANGELOG.md) and cut releases.
- [Renovate](https://docs.renovatebot.com/) opens dependency updates. Minor and patch updates merge automatically when CI passes.
- Test fixtures must not contain real session or track names.

## License

[MIT](LICENSE)
