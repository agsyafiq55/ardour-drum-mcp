# Arranging drums across a song

Genre-agnostic section logic. Genre files (e.g. `black-metal.md`) override where they disagree.

## 1. Give every section an intensity

Use `song_overview`'s density (how many tracks play), the section name, and position in the song.

| Intensity | Typical sections | Drum approach |
|---|---|---|
| low | intro, outro, breakdown with one guitar, ambient part | half time, sparse kick, cymbal on quarters or toms instead of cymbals; or no drums |
| mid | verse with vocals, riff that needs to breathe | skank / d-beat / gallop; ride or hi-hat |
| high | main riff, chorus, full-band verse in fast metal | blasts, double bass, crash or china colour |
| peak | last chorus, climax, final riff | densest groove in the song (bomb/hammer blast, bell or crash), crash every bar or two |

Plot it as a curve before choosing patterns. A song that is "high" everywhere has no peaks: drop at least one section a level so the next one hits harder.

## 2. Contrast is what makes a section hit

- Before a big section, take something away: half-time bar, a bar of only kick + cymbal, or a stop (`fill_unison_stab`), then the full groove on the downbeat with a crash.
- Change one dimension at a time between neighbouring sections: cymbal colour, or kick density, or snare placement. Changing all three sounds like a different song.
- Repeat sections: same groove the second time, but add one thing (bell instead of ride, crash every 2 bars, 2-bar turn variation).

## 3. Fills and crashes

- A fill goes in the **last bar before a real change** (new riff, new section), not every 4 bars. Long same-riff sections: one fill every 8 bars at most, and prefer a variation over a fill.
- Fill length: one beat (snare 16ths, last beat) for small changes, one bar for section changes. Half-bar fills (`fill_blast_half`) keep fast sections moving.
- **No fill that starts mid-blast-bar and cuts the riff in half.** A full-bar fill at a real transition is fine.
- The next downbeat after a fill gets **a crash** (with the kick). After a tom fill, only the crash: one hand is still coming off the toms, so no crash+china or crash+ride on that hit.
- Crash on the first downbeat of each new section (`crash_first=True`). In long sections, a crash every 4 or 8 bars marks phrases.

## 4. Tempo, meter and riffs

- Follow the riff's rhythm feel, not its notes: a tremolo riff over slow chords wants a blast or skank; a riff with accents on specific beats wants kicks or china on those accents.
- Chord changes every bar at fast tempos: blasts; chord changes every 2-4 bars: half-time or 6/8 feels can work under the same tempo.
- Meter changes: one region per section, split at the change bar. 3/4 and 6/8 versions of most styles exist (`list_patterns(time_sig="3/4")`).

## 5. Dynamics with a sampled kit

- Velocity picks the sample layer: accents 110-127, normal ~100, ghosts ~50. Ride bell and china below ~110 often trigger weak samples.
- Kick velocity: flat in loud sections for a modern, sample-steady sound; varied (lead vs second foot, phrase accents) for an organic one. Ask the user which.
- Leave `humanize` at the default 6 unless the user asks for tighter or looser; use `flat_kick=True` for a modern, steady kick. What each setting does: `velocity-humanize.md`.
