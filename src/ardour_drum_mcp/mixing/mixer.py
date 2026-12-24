"""Read and change the mixer through Ardour's MCP server, with a log so changes can be undone.

The log has one JSON list of steps per batch. A step is logged before it's made, so undo_mix can
always put it back, even after a crash or a lost connection.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ..ardour.client import ArdourError

SHOWN_PARAMS = 26
FADER_RANGE = (-193.0, 6.0)
# When several versions of a plugin are installed, prefer the ones whose values have real units.
TYPE_ORDER = ("luaproc", "lv2", "ladspa", "vst3", "lxvst")


class MixChange(BaseModel):
    """One change to one track or bus."""

    track: str = Field(description="Track or bus name, e.g. 'Vocals' or 'Master'")
    why: str = Field(description="The problem this fixes, in a few words")
    fader_db: float | None = Field(None, description="New fader level in dB (max +6)")
    pan: float | None = Field(None, ge=-100, le=100, description="-100 = left, 0 = centre, 100 = right")
    mute: bool | None = None
    send_to: str | None = Field(None, description="Existing send's target bus; use with send_db")
    send_db: float | None = None
    plugin: str | None = Field(None, description="Plugin name as shown by mixer_overview")
    number: int = Field(1, ge=1, description="Which one, if the track has several with this name")
    add: bool = Field(False, description="Add the plugin first")
    position: int | None = Field(None, ge=0, description="Where to add it in the chain, 0 = first")
    enabled: bool | None = Field(None, description="False bypasses the plugin")
    params: dict[str, float] = Field(default_factory=dict, description="Parameter label -> value, in its own unit")


class Gone(ArdourError):
    """The track, plugin or send isn't there."""


async def _routes(client: Any) -> list[dict]:
    return list((await client.call("tracks_list", {"includeHidden": True})).get("tracks", []))


async def _route_id(client: Any, name: str) -> str:
    routes = await _routes(client)
    hits = [r["id"] for r in routes if r["name"] == name]
    if len(hits) != 1:
        raise Gone(f"No track or bus called '{name}'. There are: {', '.join(r['name'] for r in routes)}")
    return hits[0]


async def _chain(client: Any, rid: str) -> list[dict]:
    return (await client.call("track_get_info", {"id": rid})).get("plugins", [])


async def _plugin_index(client: Any, rid: str, track: str, plugin: str, number: int) -> int:
    chain = await _chain(client, rid)
    hits = [p["index"] for p in chain if p["name"].lower() == plugin.lower()]
    if len(hits) < number:
        names = ", ".join(p["name"] for p in chain) or "none"
        raise Gone(f"'{track}' has no plugin '{plugin}'" + (f" number {number}" if number > 1 else "")
                          + f". It has: {names}. Use add=True to add one.")
    return hits[number - 1]


async def _params(client: Any, rid: str, index: int) -> list[dict]:
    d = await client.call("plugin_get_description", {"id": rid, "pluginIndex": index})
    return [p for p in d.get("parameters", []) if p.get("isInput") and p.get("isControl") and not p.get("isHidden")]


def _shown(p: dict, value: float | None = None) -> str:
    value = p["currentValue"] if value is None else value
    for point in p.get("scalePoints") or []:
        if isinstance(point, dict) and point.get("value") == value and point.get("label"):
            return str(point["label"])
    unit = (p.get("printFmt") or "").split("f", 1)[-1].strip().replace("%%", "%")
    return f"{value:g}{' ' + unit if unit else ''}"


# ---- reading ----


async def overview(client: Any, track: str | None = None) -> str:
    """The whole mixer, or one track with every parameter's range."""
    routes = await _routes(client)
    if track is not None:
        await _route_id(client, track)
        routes = [r for r in routes if r["name"] == track]
    lines = []
    for r in routes:
        info = await client.call("track_get_info", {"id": r["id"]})
        pan = (info.get("pan") or {}).get("position")
        head = f"{r['name']} ({r['type'].replace('_', ' ')}): fader {info['fader']['db']:.1f} dB"
        if pan is not None and abs(pan - 0.5) > 0.005:
            head += f", pan {_pan_out(pan):+.0f}"
        head += "".join(f", {k}" for k in ("mute", "solo") if info.get(k))
        lines.append(head)
        for s in info.get("sends", []):
            off = "" if s.get("active") else " (off)"
            lines.append(f"  send to {s.get('targetRouteName') or s['name']}: {s['db']:.1f} dB{off}")
        for p in info.get("plugins", []):
            params = await _params(client, r["id"], p["index"])
            off = "" if p.get("enabled") else " (bypassed)"
            if track is not None:
                lines.append(f"  {p['name']}{off}")
                lines += [f"    {q['label']} = {_shown(q)}  [{q['lower']:g} to {q['upper']:g}]" for q in params]
            else:
                extra = f", +{len(params) - SHOWN_PARAMS} more" if len(params) > SHOWN_PARAMS else ""
                lines.append(f"  {p['name']}{off}: "
                             + ", ".join(f"{q['label']} {_shown(q)}" for q in params[:SHOWN_PARAMS]) + extra)
    return "\n".join(lines)


def _pan_out(position: float) -> float:
    return (0.5 - position) * 200  # Ardour: 1.0 = left, 0.0 = right


# ---- changing ----


async def _plan(client: Any, c: MixChange) -> list[dict]:
    """Check one change against the live session. Each step holds the call to make and the call that undoes it."""
    rid = await _route_id(client, c.track)
    info = await client.call("track_get_info", {"id": rid})
    steps: list[dict] = []

    def step(text: str, tool: str, args: dict, old: dict, **more: Any) -> None:
        steps.append({"track": c.track, "text": text, "tool": tool, "args": args, "old": old, **more})

    if c.fader_db is not None:
        if not FADER_RANGE[0] <= c.fader_db <= FADER_RANGE[1]:
            raise ArdourError(f"Fader for '{c.track}' must be {FADER_RANGE[0]:g} to +{FADER_RANGE[1]:g} dB.")
        old = info["fader"]["db"]
        step(f"fader {old:.1f} -> {c.fader_db:.1f} dB", "track_set_fader_db", {"db": c.fader_db}, {"db": old})
    if c.pan is not None:
        old = (info.get("pan") or {}).get("position")
        if old is None:
            raise ArdourError(f"'{c.track}' has no pan control.")
        step(f"pan {_pan_out(old):+.0f} -> {c.pan:+.0f}", "track_set_pan",
             {"position": 0.5 - c.pan / 200}, {"position": old})
    if c.mute is not None:
        step(f"mute {info.get('mute')} -> {c.mute}", "track_set_mute", {"value": c.mute}, {"value": info.get("mute")})
    if (c.send_to is None) != (c.send_db is None):
        raise ArdourError("send_to and send_db go together.")
    if c.send_to is not None:
        send = next((s for s in info.get("sends", []) if s.get("targetRouteName") == c.send_to), None)
        if send is None:
            raise ArdourError(f"'{c.track}' has no send to '{c.send_to}'.")
        step(f"send to {c.send_to} {send['db']:.1f} -> {c.send_db:.1f} dB", "track_set_send_level_db",
             {"sendIndex": send["index"], "db": c.send_db}, {"sendIndex": send["index"], "db": send["db"]})

    if c.plugin is None:
        if c.params or c.enabled is not None or c.add:
            raise ArdourError(f"Name the plugin to change on '{c.track}'.")
        return steps
    if c.add:
        found = await _find_plugin(client, c.plugin)
        # Ardour's own `position` also counts the fader and sends, so the plugin is moved into place afterwards.
        args = {"pluginId": found["pluginId"], "enabled": c.enabled is not False}
        settings = ", ".join(f"{k} {v:g}" for k, v in c.params.items())
        step(f"add {found['name']} ({found['typeLabel']})" + (" bypassed" if c.enabled is False else "")
             + (f" with {settings}" if settings else ""), "plugin_add_by_plugin_id", args, {},
             plugin=found["name"], params=c.params, position=c.position, before=[p["name"] for p in info["plugins"]])
        return steps
    index = await _plugin_index(client, rid, c.track, c.plugin, c.number)
    where = {"plugin": c.plugin, "number": c.number}
    if c.enabled is not None:
        old = next(p for p in info["plugins"] if p["index"] == index)["enabled"]
        step(f"{c.plugin} {'on' if c.enabled else 'bypassed'}", "plugin_set_enabled",
             {"enabled": c.enabled}, {"enabled": old}, **where)
    steps += _param_steps(c.track, c.plugin, c.number, c.params, await _params(client, rid, index) if c.params else [])
    return steps


def _param_steps(track: str, plugin: str, number: int, wanted: dict[str, float], have: list[dict]) -> list[dict]:
    steps = []
    for label, value in wanted.items():
        p = next((p for p in have if p["label"].lower() == label.lower()), None)
        if p is None:
            raise ArdourError(f"{plugin} on '{track}' has no '{label}'. It has: {', '.join(q['label'] for q in have)}")
        if not p["lower"] <= value <= p["upper"]:
            raise ArdourError(f"{plugin} {p['label']} must be {p['lower']:g} to {p['upper']:g}, not {value:g}.")
        steps.append({
            "track": track, "plugin": plugin, "number": number,
            "text": f"{plugin} {p['label']} {_shown(p)} -> {_shown(p, value)}",
            "tool": "plugin_set_parameter_by_control_value",
            "args": {"controlId": p["controlId"], "value": value},
            "old": {"controlId": p["controlId"], "value": p["currentValue"]}})
    return steps


async def _find_plugin(client: Any, name: str) -> dict:
    found = (await client.call("plugin_list_available", {"search": name})).get("plugins", [])
    exact = [p for p in found if p["name"].lower() == name.lower() and p.get("isEffect", True)]
    if not exact:
        near = ", ".join(sorted({p["name"] for p in found})[:12]) or "nothing similar"
        raise ArdourError(f"No plugin called exactly '{name}' is installed. Found: {near}.")
    return min(exact, key=lambda p: TYPE_ORDER.index(p["type"]) if p["type"] in TYPE_ORDER else len(TYPE_ORDER))


async def _run(client: Any, s: dict, args: dict) -> None:
    rid = await _route_id(client, s["track"])
    full = {"id": rid, **args}
    if s.get("plugin") and s["tool"] != "plugin_add_by_plugin_id":
        full["pluginIndex"] = await _plugin_index(client, rid, s["track"], s["plugin"], s["number"])
    await client.call(s["tool"], full)


async def _add(client: Any, s: dict, save: Callable[[], None]) -> None:
    """Add a plugin, move it into place and note in `s` which one it became."""
    rid = await _route_id(client, s["track"])

    def place(names: list[str], at: int) -> dict:
        return {"chain": names, "number": names[: at + 1].count(names[at])}

    def note(answer: dict, key: str) -> tuple[int, list[dict]]:
        chain = answer.get("plugins", [])
        names = [p["name"] for p in chain]
        at = next((i for i, p in enumerate(chain) if p["index"] == answer.get(key)), None)
        if at is None:
            raise ArdourError(f"Ardour didn't say where it put {s['plugin']} on '{s['track']}'.")
        s.update(plugin=names[at], places=[place(names, at)])
        save()
        return at, chain

    async def move(to: int, key: str, tool: str, args: dict) -> tuple[int, list[dict]]:
        names = [p["name"] for i, p in enumerate(chain) if i != at]
        s["places"].append(place([*names[:to], s["plugin"], *names[to:]], to))  # in case the answer gets lost
        save()
        return note(await client.call(tool, {"id": rid, **args}), key)

    at, chain = note(await client.call(s["tool"], {"id": rid, **s["args"]}), "pluginIndex")
    last = len(chain) - 1
    want = last if s["position"] is None else min(s["position"], last)
    before_fader = sum(bool(p["preFader"]) for i, p in enumerate(chain) if i != at)
    if chain[at]["preFader"] == (want > before_fader):  # it belongs on the other side of the fader
        after = want > before_fader
        at, chain = await move(last if after else before_fader, "resolvedPluginIndex", "plugin_set_position",
                               {"pluginIndex": chain[at]["index"], "postFader": after})
    if at != want:
        at, chain = await move(want, "resolvedToIndex", "plugin_reorder",
                               {"fromIndex": chain[at]["index"], "toIndex": chain[want]["index"]})
    if at != want:
        raise ArdourError(f"Ardour put {s['plugin']} in the wrong place on '{s['track']}'.")
    s["number"] = s["places"][0]["number"]
    s["text"] += f", place {at + 1} of {len(chain)}" + ("" if chain[at]["preFader"] else " (after the fader)")


async def _undo_add(client: Any, s: dict) -> str | None:
    """Remove an added plugin, if it's certain which one that is. Returns why it was left, if it was."""
    rid = await _route_id(client, s["track"])
    chain = await _chain(client, rid)
    names = [p["name"] for p in chain]
    if names == s["before"]:
        return None
    numbers = {p["number"] for p in s.get("places", []) if p["chain"] == names}
    if len(numbers) == 1:
        at = [i for i, n in enumerate(names) if n == s["plugin"]][numbers.pop() - 1]
    else:
        # The chain changed since, or the connection was lost before Ardour's answer came.
        extra = list((Counter(names) - Counter(s["before"])).elements())
        if not extra:
            return "it's already gone"
        if len(extra) > 1 or names.count(extra[0]) > 1:
            return "other plugins on the track changed too, so it isn't clear which one to remove. Remove it by hand"
        at = names.index(extra[0])
    await client.call("plugin_remove", {"id": rid, "pluginIndex": chain[at]["index"]})
    return None


async def _undo_step(client: Any, s: dict, force: bool) -> str | None:
    """Put one step back, unless the user has changed the same thing since. Returns why it was left, if it was."""
    if s["tool"] == "plugin_add_by_plugin_id":
        return await _undo_add(client, s)
    now = await _current(client, s)
    if not force and now is not None and not isinstance(now, bool) and _off(s, now, "args"):
        return "it was changed by hand since" if _off(s, now, "old") else None
    if s.get("added"):
        return None  # goes away with its plugin
    await _run(client, s, s["old"])
    now = await _current(client, s)
    if _off(s, now, "old"):
        raise ArdourError(f"Ardour still reports {now}")
    return None


async def _current(client: Any, s: dict) -> float | bool | None:
    """The live value a step was meant to set."""
    rid = await _route_id(client, s["track"])
    if s["tool"] == "plugin_set_parameter_by_control_value":
        index = await _plugin_index(client, rid, s["track"], s["plugin"], s["number"])
        return next(p["currentValue"] for p in await _params(client, rid, index)
                    if p["controlId"] == s["args"]["controlId"])
    info = await client.call("track_get_info", {"id": rid})
    if s["tool"] == "track_set_fader_db":
        return info["fader"]["db"]
    if s["tool"] == "track_set_pan":
        return info["pan"]["position"]
    if s["tool"] == "track_set_send_level_db":
        level = next((x["db"] for x in info["sends"] if x["index"] == s["args"]["sendIndex"]), None)
        if level is None:
            raise Gone(f"'{s['track']}' no longer has that send.")
        return level
    if s["tool"] == "plugin_set_enabled":
        index = await _plugin_index(client, rid, s["track"], s["plugin"], s["number"])
        return next(p["enabled"] for p in info["plugins"] if p["index"] == index)
    return None  # mute shows up late in track_get_info; adding a plugin is checked in _add


def _off(s: dict, now: float | bool | None, key: str) -> bool:
    """Is the live value different from the step's new ("args") or old ("old") value?"""
    if now is None:
        return False
    want, other = (next(float(v) for k, v in s[x].items() if k not in ("controlId", "sendIndex"))
                   for x in (key, "old" if key == "args" else "args"))
    slack = max(0.02, abs(want) * 0.01)
    if want != other:
        slack = min(slack, abs(want - other) / 2)  # an ignored change mustn't pass as made
    return abs(float(now) - want) > slack


async def preview(client: Any, changes: list[MixChange]) -> list[str]:
    lines = []
    for c in changes:
        steps = await _plan(client, c)
        if not steps:
            raise ArdourError(f"The change for '{c.track}' doesn't change anything.")
        lines += [f"  {s['track']}: {s['text']}  ({c.why})" for s in steps]
    return lines


async def apply(client: Any, changes: list[MixChange], log: Path) -> list[str]:
    """Make the changes and log them. If one fails, everything in this batch is put back."""
    await preview(client, changes)  # catch bad names and values before touching anything
    batches = _read_log(log)
    done: list[dict] = []

    def save() -> None:
        _write_log(log, [*batches, done] if done else batches)

    async def make(s: dict) -> None:
        done.append(s)
        save()
        if s["tool"] == "plugin_add_by_plugin_id":
            await _add(client, s, save)
            save()
            if s["params"]:
                rid = await _route_id(client, s["track"])
                index = await _plugin_index(client, rid, s["track"], s["plugin"], s["number"])
                have = await _params(client, rid, index)
                for p in _param_steps(s["track"], s["plugin"], s["number"], s["params"], have):
                    await make({**p, "added": True})
            return
        await _run(client, s, s["args"])
        now = await _current(client, s)
        if _off(s, now, "args"):
            raise ArdourError(f"{s['track']}: {s['text']} didn't stick; Ardour reports {now}.")

    try:
        # Plugins are added last, so `number` still means what mixer_overview showed.
        for c in sorted(changes, key=lambda c: c.add):
            for s in await _plan(client, c):
                await make(s)
    except Exception as exc:
        _, left, failed = await _undo_all(client, done, force=True)
        done[:] = failed
        save()
        state = "Everything in this batch was put back."
        if left or failed:
            state = "Not put back: " + "; ".join([*left, *(f"{s['track']}: {s['text']}" for s in failed)]) + "."
        if failed:
            state += " Once Ardour answers again, undo_mix puts back the rest."
        raise ArdourError(f"{exc} {state}") from None
    return [f"  {s['track']}: {s['text']}" for s in done]


async def _undo_all(client: Any, steps: list[dict], force: bool = False) -> tuple[list[str], list[str], list[dict]]:
    """Put steps back, last one first. Returns what was undone, what was left alone and why, and the
    steps that failed. `force` also undoes values that don't match what was asked for."""
    undone, left, failed = [], [], []
    kept = {}  # added plugins that have to stay, and why
    for s in reversed(steps):
        name = f"{s['track']}: {s['text']}"
        plugin = (s["track"], s.get("plugin"), s.get("number"))
        try:
            is_add = s["tool"] == "plugin_add_by_plugin_id"
            why = kept.get(plugin) if is_add else None
            why = why or await _undo_step(client, s, force)
        except Gone:
            if s.get("added"):
                continue
            why = "it no longer exists"
        except ArdourError:
            failed.insert(0, s)
            continue
        if why:
            left.append(f"{name} ({why})")
            if s.get("added"):
                kept[plugin] = "its settings were changed by hand since"
        else:
            undone.append(name)
    return undone, left, failed


async def undo_last(client: Any, log: Path) -> list[str]:
    batches = _read_log(log)
    if not batches:
        raise ArdourError("There are no mix changes left to undo.")
    undone, left, failed = await _undo_all(client, batches.pop())
    _write_log(log, [*batches, failed] if failed else batches)
    lines = [f"  undid {x}" for x in undone] + [f"  left alone {x}" for x in left]
    if failed:
        lines += [f"  FAILED {s['track']}: {s['text']}" for s in failed]
        raise ArdourError("Not everything could be put back. The failed steps are still in the log: "
                          "check that Ardour is running, then run undo_mix again.\n" + "\n".join(lines))
    return lines


def _read_log(log: Path) -> list[list[dict]]:
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.is_file() else []


def _write_log(log: Path, batches: list[list[dict]]) -> None:
    if not batches:
        log.unlink(missing_ok=True)
        return
    log.parent.mkdir(parents=True, exist_ok=True)
    new = log.with_suffix(".new")
    new.write_text("".join(json.dumps(b) + "\n" for b in batches), encoding="utf-8")
    new.replace(log)  # in one go, so a crash can't leave half a log
