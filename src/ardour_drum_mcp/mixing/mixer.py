"""Read and change the mixer through Ardour's MCP server, with a log so changes can be undone."""

from __future__ import annotations

import json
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


async def _routes(client: Any) -> list[dict]:
    return list((await client.call("tracks_list", {"includeHidden": True})).get("tracks", []))


async def _route_id(client: Any, name: str) -> str:
    routes = await _routes(client)
    hits = [r["id"] for r in routes if r["name"] == name]
    if len(hits) != 1:
        raise ArdourError(f"No track or bus called '{name}'. There are: {', '.join(r['name'] for r in routes)}")
    return hits[0]


async def _plugin_index(client: Any, rid: str, track: str, plugin: str, number: int) -> int:
    chain = (await client.call("track_get_info", {"id": rid})).get("plugins", [])
    hits = [p["index"] for p in chain if p["name"].lower() == plugin.lower()]
    if len(hits) < number:
        names = ", ".join(p["name"] for p in chain) or "none"
        raise ArdourError(f"'{track}' has no plugin '{plugin}'" + (f" number {number}" if number > 1 else "")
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
        args = {"pluginId": found["pluginId"], "enabled": True}
        if c.position is not None:
            args["position"] = c.position
        settings = ", ".join(f"{k} {v:g}" for k, v in c.params.items())
        step(f"add {found['name']} ({found['typeLabel']})" + (f" with {settings}" if settings else ""),
             "plugin_add_by_plugin_id", args, {}, plugin=found["name"], params=c.params)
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


async def _add(client: Any, s: dict) -> dict:
    """Add a plugin and work out which one it became: Ardour doesn't always honour the position."""
    rid = await _route_id(client, s["track"])
    before = [p["name"] for p in (await client.call("track_get_info", {"id": rid})).get("plugins", [])]
    await client.call(s["tool"], {"id": rid, **s["args"]})
    after = [p["name"] for p in (await client.call("track_get_info", {"id": rid})).get("plugins", [])]
    if len(after) != len(before) + 1:
        raise ArdourError(f"Ardour didn't add {s['plugin']} to '{s['track']}'.")
    at = next((i for i, (a, b) in enumerate(zip(before, after)) if a != b), len(before))
    want = s["args"].get("position")
    if want is not None and want < len(after) and at != want:
        await client.call("plugin_reorder", {"id": rid, "fromIndex": at, "toIndex": want})
        after = [p["name"] for p in (await client.call("track_get_info", {"id": rid})).get("plugins", [])]
        at = want
    return {**s, "plugin": after[at], "number": after[: at + 1].count(after[at])}


async def _undo_step(client: Any, s: dict) -> None:
    if s["tool"] == "plugin_add_by_plugin_id":
        rid = await _route_id(client, s["track"])
        index = await _plugin_index(client, rid, s["track"], s["plugin"], s["number"])
        await client.call("plugin_remove", {"id": rid, "pluginIndex": index})
    else:
        await _run(client, s, s["old"])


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
        return next(x["db"] for x in info["sends"] if x["index"] == s["args"]["sendIndex"])
    if s["tool"] == "plugin_set_enabled":
        index = await _plugin_index(client, rid, s["track"], s["plugin"], s["number"])
        return next(p["enabled"] for p in info["plugins"] if p["index"] == index)
    return None  # mute shows up late in track_get_info; adding a plugin is checked in _add


def _wrong(s: dict, now: float | bool | None) -> bool:
    if now is None:
        return False
    want = next(v for k, v in s["args"].items() if k not in ("controlId", "sendIndex"))
    return abs(float(now) - float(want)) > max(0.02, abs(float(want)) * 0.01)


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
    done: list[dict] = []
    try:
        for c in changes:
            for s in await _plan(client, c):
                if s["tool"] == "plugin_add_by_plugin_id":
                    extra = await _add_logged(client, s, done)
                else:
                    extra = [s]
                for e in extra:
                    done.append(e)
                    await _run(client, e, e["args"])
                    now = await _current(client, e)
                    if _wrong(e, now):
                        raise ArdourError(f"{e['track']}: {e['text']} didn't stick; Ardour reports {now}.")
    except ArdourError as exc:
        problems = await _undo_all(client, done)
        state = "Everything in this batch was put back." if not problems else "Not put back: " + "; ".join(problems)
        raise ArdourError(f"{exc} {state}") from None
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as f:
        f.write(json.dumps(done) + "\n")
    return [f"  {s['track']}: {s['text']}" for s in done]


async def _add_logged(client: Any, s: dict, done: list[dict]) -> list[dict]:
    """Add a plugin and return the steps for its settings."""
    added = await _add(client, s)
    done.append(added)  # logged before its settings are checked, so a bad setting still removes it
    rid = await _route_id(client, s["track"])
    index = await _plugin_index(client, rid, s["track"], added["plugin"], added["number"])
    have = await _params(client, rid, index) if s["params"] else []
    return _param_steps(s["track"], added["plugin"], added["number"], s["params"], have)


async def _undo_all(client: Any, steps: list[dict]) -> list[str]:
    problems = []
    for s in reversed(steps):
        try:
            await _undo_step(client, s)
        except ArdourError as exc:
            problems.append(f"{s['track']}: {s['text']} ({exc})")
    return problems


async def undo_last(client: Any, log: Path) -> list[str]:
    batches = log.read_text(encoding="utf-8").splitlines() if log.is_file() else []
    if not batches:
        raise ArdourError("There are no mix changes left to undo.")
    steps = json.loads(batches[-1])
    problems = await _undo_all(client, steps)
    log.write_text("".join(b + "\n" for b in batches[:-1]), encoding="utf-8")
    lines = [f"  undid {s['track']}: {s['text']}" for s in reversed(steps)]
    return lines + [f"  FAILED {p}" for p in problems]
