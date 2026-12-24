# Ardour plugins for each job

What's installed differs per machine: check with `plugin_list_available(search=...)` before proposing a plugin, and fall back to the next one in the row. **Never guess parameter names or ranges**: read them with `mixer_overview(track="...")`.

## By job

| Job | First choice (ships with Ardour) | Alternatives (common LV2 packs) |
|---|---|---|
| Parametric EQ, HPF/LPF | ACE EQ (a-EQ: shelves + 4 bands); ACE High/Low Pass Filter | x42-eq (fil4: HPF/LPF + 6 bands), LSP Parametric Equalizer |
| Dynamic EQ (harshness, vocal-keyed dip) | none | ZamDynamicEQ, LSP Dynamic Processor or LSP Multiband Compressor (with sidechain), Calf Multiband Compressor |
| Compressor | ACE Compressor (has a sidechain input) | x42 Dark Compressor (darc), LSP Compressor / Sidechain Compressor, Calf Compressor |
| Gate / expander (kick, toms) | ACE Expander | LSP Gate, Calf Gate |
| De-esser | none | Calf Deesser, LSP Dynamic Processor (band-limited sidechain) |
| Saturation / distortion | none | ZamTube, ZamAutoSat, Calf Saturator |
| Delay | ACE Delay (tempo sync) | Calf Vintage Delay, LSP Artistic Delay |
| Reverb | ACE Reverb (simple) | Dragonfly Plate / Room / Hall, Calf Reverb |
| Clipper | none | LSP Clipper |
| Limiter (true peak) | none | ZaMaximX2, x42-dpl (Digital Peak Limiter, true-peak option), LSP Limiter |
| Loudness meter | Ardour's Loudness Assistant (by hand) | x42-meters EBU R128 |
| Drums (instrument) | none | DrumGizmo (multi-out per drum) |

## Applying a setting

1. `mixer_overview(track="...")` shows the track's plugins, setting names, units and allowed ranges.
2. `apply_mix` with `plugin` and `params` changes them by name. `"add": true` adds the plugin first; `position` places it.
3. The first preview of a new plugin can't check its setting names, because it isn't on the track yet. If one is wrong, the plugin is removed again and the error lists the right names.

Traps:

- **LSP plugins in their VST version** show every setting as 0 to 1 with no unit, so a wanted dB or Hz value has to be guessed. Prefer ACE, Zam or the LV2 versions, which use real units.
- **ACE EQ's `Gain L` and `Gain H`** are shelves (everything below or above a point). `Gain 1` to `Gain 4` are bells (one area).
- Adding a **new bus or send** needs Ardour's own MCP server: `buses_add`, then `track_add_send(id, targetId, db, postFader)`. `apply_mix` can then set the send level.
- Sidechain inputs and output routing can't be set through MCP: tell the user what to connect.
