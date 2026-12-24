---
name: metal-mixing
description: Mix and master a song in Ardour (metal first, other genres too) - check how it sounds by rendering and measuring it, then fix balance, EQ, compression, reverb, master bus and loudness. Use when the user asks to mix, master, auto-mix, review or "listen to" a mix, or asks how to EQ, compress, balance, glue, or make something punchier/louder/clearer/pop.
---

# Mixing in Ardour

The knowledge lives in the `ardour-drums` MCP server, so every MCP app gets it, not only Claude Code.

1. Call `mixing_guide("start")` and follow it. It has the workflow, the rules and the list of other topics.
2. Use `check_mix`, `mixer_overview`, `apply_mix` and `undo_mix` from the same server for the work itself.

If the server isn't connected, read the same pages in `src/ardour_drum_mcp/mixing/guides/` (start with `start.md`). Without the tools, give advice only and don't claim to have measured anything.

When we learn something musical, update the pages in that folder.
