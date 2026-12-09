# Ardour plugins for each job

What's installed differs per machine: check with `plugin_list_available(search=...)` before proposing a plugin, and fall back to the next one in the row. **Never guess parameter names or ranges**: after adding a plugin, call `plugin_get_description` and use its control ids with `plugin_set_parameter_by_control_value`, then read back.

## By job

| Job | First choice (ships with Ardour) | Alternatives (common LV2 packs) |
|---|---|---|
| Parametric EQ, HPF/LPF | ACE EQ (a-EQ: shelves + 4 bands); ACE High/Low Pass Filter | x42-eq (fil4: HPF/LPF + 6 bands), LSP Parametric Equalizer |
| Dynamic EQ (harshness, vocal-keyed dip) | none | LSP Dynamic Processor or LSP Multiband Compressor (with sidechain), Calf Multiband Compressor |
| Compressor | ACE Compressor (has a sidechain input) | x42 Dark Compressor (darc), LSP Compressor / Sidechain Compressor, Calf Compressor |
| Gate / expander (kick, toms) | ACE Expander | LSP Gate, Calf Gate |
| De-esser | none | Calf Deesser, LSP Dynamic Processor (band-limited sidechain) |
| Saturation / distortion | none | Calf Saturator |
| Delay | ACE Delay (tempo sync) | Calf Vintage Delay, LSP Artistic Delay |
| Reverb | ACE Reverb (simple) | Dragonfly Plate / Room / Hall, Calf Reverb |
| Clipper | none | LSP Clipper |
| Limiter (true peak) | none | x42-dpl (Digital Peak Limiter, true-peak option), LSP Limiter |
| Loudness meter | Ardour's Loudness Assistant (by hand) | x42-meters EBU R128 |
| Drums (instrument) | none | DrumGizmo (multi-out per drum) |

## Applying a setting (MCP)

1. `track_get_info(id)` → find the plugin by name in the chain; note its index.
2. If missing: `plugin_list_available(search="...")` → `plugin_add_by_plugin_id(id, pluginId, position)` → re-read the chain (positions can be wrong, especially on the Master bus).
3. `plugin_get_description(id, pluginIndex)` → find the control by label; note its range and current value.
4. Log the old value, then `plugin_set_parameter_by_control_value(id, pluginIndex, controlId, value)`.
5. Re-read with `plugin_get_description` and report old → new.

Sends: `buses_add`, then `track_add_send(id, targetId, db, postFader)`, `track_set_send_level_db`. Sidechain inputs and output routing can't be set through MCP: tell the user what to connect.

Roadmap §4 plans a `set_plugin_params(track, plugin_name, {label: value})` helper that does steps 1-5 in one call.
