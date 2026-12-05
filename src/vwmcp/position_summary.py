"""Read Spotlight positions and their assigned fixture summaries in one job."""

from __future__ import annotations

import json

from mcp.server.mcpserver.exceptions import ToolError

from vwmcp import app, calls
from vwmcp.client import BridgeError


POSITION_SOURCE = """
def summarize_positions(include_devices, expected_document):
    import os
    if expected_document and os.path.realpath(current_document()) != os.path.realpath(expected_document):
        raise RuntimeError("wrong_document: active Vectorworks file differs from the bound project")

    devices = {}
    grouped_summary = {}
    fields = ("Unit Number", "Channel", "Inst Type", "Purpose")
    for h in lighting_devices():
        name = _str(vs.GetRField(h, LD, "Position"))
        summary_name = name.strip()
        if include_devices:
            row = ld_row(h, fields)
            devices.setdefault(name, []).append(row)
        else:
            row = {}
            if summary_name:
                row = {field: _str(vs.GetRField(h, LD, field)) for field in ("Inst Type", "Channel")}
            devices[name] = devices.get(name, 0) + 1
        if summary_name:
            grouped_summary.setdefault(summary_name, []).append((
                row["Inst Type"], row["Channel"],
                _str(vs.GetRField(h, LD, "UniverseAddress")),
            ))

    def count(name):
        return len(devices.get(name, [])) if include_devices else devices.get(name, 0)

    positions, named = [], set()
    for h in all_objects("(T=86)"):
        plugin = pio_name(h)
        if plugin not in POSITION_PLUGINS:
            continue
        name = _str(vs.GetRField(h, plugin, POSITION_PLUGINS[plugin]))
        named.add(name)
        position = {
            "name": name, "uuid": h_uuid(h), "kind": plugin,
            "layer": _str(vs.GetLName(vs.GetLayer(h))),
            "device_count": count(name) if name else 0,
        }
        if include_devices and name:
            position["devices"] = sorted(devices.get(name, []), key=lambda row: _natural(row["Unit Number"]))
        positions.append(position)
    positions.sort(key=lambda position: _natural(position["name"]))

    by_name = []
    normalized_names = {name.strip() for name in named}
    for name in sorted(grouped_summary, key=_natural):
        rows = grouped_summary[name]
        types, universes, channels, unpatched = {}, set(), [], 0
        for instrument, channel, address in rows:
            types[instrument] = types.get(instrument, 0) + 1
            try:
                channels.append(int(channel))
            except ValueError:
                pass
            try:
                universe, dmx_channel = (int(part) for part in address.split("/"))
                if universe < 1 or dmx_channel < 1:
                    raise ValueError("unpatched address")
                universes.add(universe)
            except ValueError:
                unpatched += 1
        by_name.append({
            "name": name, "has_object": name in normalized_names,
            "device_count": len(rows),
            "inst_types": dict(sorted(types.items(), key=lambda item: -item[1])),
            "universes": sorted(universes),
            "channels": [min(channels), max(channels)] if channels else None,
            "unpatched": unpatched,
        })
    return {
        "positions": positions,
        "by_name": by_name,
        "unassigned_device_count": count(""),
        "device_positions_without_object": {name: count(name) for name in devices if name and name not in named},
    }
"""


def read_positions(include_devices: bool) -> dict:
    """Run under the existing read tool's operation lock."""
    bridge = app.get_bridge()
    params = {"include_devices": include_devices, "expected_document": bridge.bound_document}
    code = (
        f"{calls.VWLIB_SOURCE}\n{POSITION_SOURCE}\n"
        "import json as _position_json\n"
        f"result = summarize_positions(**_position_json.loads({json.dumps(params)!r}))\n"
    )
    try:
        return calls.raise_for_result(bridge.run(code))["value"]
    except calls.VWError as error:
        raise ToolError(f"{error}\n\n{error.traceback}".strip()) from error
    except BridgeError as error:
        raise ToolError(str(error)) from error
