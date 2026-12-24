# Master bus

Labels: [C] consensus, [D] disagree, [O] one source, [I] inference.

## Typical chain [C]

| # | Stage | Settings |
|---|---|---|
| 1 | Corrective EQ | small, broad moves only |
| 2 | Glue compressor | 1.5-2:1, ~30 ms attack (lets kick/snare transients through), fast or auto release, ~1-2 dB gain reduction |
| 3 | Clipper (optional) | shaves 1-3 dB of transient tips, so the limiter works less on drum-heavy material [D: some rarely use one; it should never replace the limiter] |
| 4 | Limiter (last) | ceiling −1 dBTP (true peak), ideally ~1 dB of limiting per stage |
| 5 | Meter | EBU R128 loudness meter after the limiter; target in `workflow.md` |

## Lesson from our first session: pumping

A master compressor with a **fast attack** and a limiter with a **25 ms release** flattened the kick and made the guitars pump ("helicopter" guitars) under 16th double bass. Slower attack and release on the master did more for the drums than any kick EQ.

Rules that follow [I]:
- Glue attack ≥ 20-30 ms, release auto or ≥ 100 ms.
- Limiter release: auto, or long enough that the gain doesn't recover between 16th kicks (≥ 60-100 ms at 200+ bpm).
- Test every master change on the fastest double-bass and blast sections.

## Ardour specifics

- Ardour doesn't always put a new plugin where asked on the Master bus. `apply_mix` with `position` moves it to the right place.
- Change the master with `apply_mix`, which logs old values, so `undo_mix` can put them back.
- Plugins for each stage: see `ardour-plugins.md`.
