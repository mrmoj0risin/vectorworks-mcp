"""Read Braceworks metadata following upstream vectorworks-mcp.

This code is appended to vwlib.py inside Vectorworks Python 3.9.
"""

import math
import os
import re
from collections import defaultdict


def _rigging_number(text):
    try:
        value = float(text)
    except (ValueError, TypeError):
        return None
    return value if math.isfinite(value) else None


def _rigging_length(text, units_per_inch):
    value = text.strip()
    match = re.fullmatch(r"(-?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(mm|cm|m|in|\"|ft|')?", value)
    if match:
        amount = _rigging_number(match[1])
        factors = {"mm": units_per_inch / 25.4, "cm": units_per_inch / 2.54,
                   "m": units_per_inch / 0.0254, "in": units_per_inch, '"': units_per_inch,
                   "ft": 12 * units_per_inch, "'": 12 * units_per_inch, None: 1}
        return None if amount is None else amount * factors[match[2]]
    match = re.fullmatch(r"(-?)(\d+)'\s*(\d+(?:\.\d+)?)(?:\s*(\d+)/(\d+))?\"?", value)
    if match and match[5] != "0":
        fraction = float(match[4]) / float(match[5]) if match[4] else 0
        sign = -1 if match[1] else 1
        return sign * (12 * int(match[2]) + float(match[3]) + fraction) * units_per_inch
    return None


def _rigging_sum(values):
    """Mark the total unavailable when any relevant record field is missing."""
    values = list(values)
    return None if any(value is None for value in values) else sum(values)


def _rigging_document(expected_document):
    document = current_document()
    if expected_document is not None and (
        not document or not os.path.isabs(document)
        or os.path.realpath(document) != expected_document
    ):
        raise RuntimeError("wrong_document: active document changed before inventory read")
    return document


def _rigging_objects(plugin, layer):
    for handle in all_objects("(PON='%s')" % plugin):
        if pio_name(handle) != plugin:
            continue
        layer_name = _str(vs.GetLName(vs.GetLayer(handle)))
        if layer is None or layer_name == layer:
            yield handle, layer_name


def _rigging_extent(handle):
    if not hasattr(vs, "Get3DCntr"):
        return None, None
    (x, y), z = vs.Get3DCntr(handle)
    depth, width, height = vs.Get3DInfo(handle)
    return [x, y, z], [width, depth, height]


def _ordered_truss(pieces):
    by_uuid = {piece["uuid"]: piece for piece in pieces}
    links = defaultdict(list)
    starts = []
    for piece in pieces:
        if piece["previous"] in by_uuid:
            links[piece["previous"]].append(piece["uuid"])
        else:
            starts.append(piece["uuid"])
    ordered, seen = [], set()
    # Follow valid chains first, then include cycles, forks and broken runs.
    stack = list(reversed(starts))
    while stack:
        uuid = stack.pop()
        if uuid in seen:
            continue
        seen.add(uuid)
        ordered.append(by_uuid[uuid])
        stack.extend(reversed(links[uuid]))
    linked = len(starts) == 1 and len(seen) == len(pieces) and all(len(targets) <= 1 for targets in links.values())
    ordered.extend(piece for piece in pieces if piece["uuid"] not in seen)
    return ordered, linked


def _truss_bounds(pieces):
    extents = [(piece["center"], piece["size"]) for piece in pieces]
    if not extents or any(center is None for center, _ in extents):
        return None
    return [
        [min(center[axis] - size[axis] / 2 for center, size in extents) for axis in (0, 1)],
        [max(center[axis] + size[axis] / 2 for center, size in extents) for axis in (0, 1)],
    ]


def list_truss(system, layer, expected_document):
    document = _rigging_document(expected_document)
    groups = defaultdict(list)
    units_per_inch = float(vs.GetUnits()[3])
    for handle, layer_name in _rigging_objects("TrussItem", layer):
        def field(name):
            return _str(vs.GetRField(handle, "TrussItem", name))

        system_name = field("TrussSystem")
        if system is not None and system_name != system:
            continue
        center, size = _rigging_extent(handle)
        weight = _rigging_number(field("Weight"))
        groups[system_name].append({
            "uuid": h_uuid(handle), "symbol": field("Symbol"), "previous": field("C_START_UUID"),
            "length": _rigging_length(field("Length"), units_per_inch),
            "weight_kg": weight / 1000.0 if weight is not None else None,
            "position": field("PositionName"), "class": _str(vs.GetClass(handle)),
            "layer": layer_name, "center": center, "size": size,
        })

    runs = []
    for system_name in sorted(groups, key=_natural):
        pieces, linked = _ordered_truss(groups[system_name])
        runs.append({
            "system": system_name, "count": len(pieces), "linked": linked,
            "total_length": _rigging_sum(piece["length"] for piece in pieces),
            "total_weight_kg": _rigging_sum(piece["weight_kg"] for piece in pieces),
            "positions": sorted({piece["position"] for piece in pieces if piece["position"]}),
            "symbols": sorted({piece["symbol"] for piece in pieces if piece["symbol"]}),
            "bbox": _truss_bounds(pieces), "pieces": pieces,
        })
    return {"document": document, "runs": runs, "total_pieces": sum(run["count"] for run in runs),
            "total_length": _rigging_sum(run["total_length"] for run in runs)}


def list_hoists(location, layer, expected_document):
    document = _rigging_document(expected_document)
    rows = []
    for handle, layer_name in _rigging_objects("BrxHoist", layer):
        def field(name):
            return _str(vs.GetRField(handle, "BrxHoist", name))

        location_name = field("Location")
        if location is not None and location_name.casefold() != location.casefold():
            continue
        x, y = vs.GetSymLoc(handle)
        capacity = _rigging_number(field("Capacity"))
        direction = field("HoistPos").casefold()
        rows.append({
            "uuid": h_uuid(handle), "id": field("HoistID"), "symbol": field("HoistName"),
            "location": location_name, "function": field("Function"),
            "direction": {"hoist down": "down", "hoist up": "up"}.get(direction),
            "capacity_kg": capacity / 1000.0 if capacity is not None else None,
            "hook_height_mm": _rigging_number(field("DistanceFromLow")),
            "hook_height": field("HiHook_formated"),
            "weight_with_chain": field("WeightWithChain_formated"),
            "truss_system_top": field("TrussSysTop"), "truss_system_bottom": field("TrussSysBottom"),
            "notes": field("Notes"), "class": _str(vs.GetClass(handle)), "layer": layer_name,
            "x": x, "y": y,
        })
    rows.sort(key=lambda row: (row["location"].casefold(), _natural(row["id"])))
    return {"document": document, "count": len(rows), "hoists": rows,
            "total_capacity_kg": _rigging_sum(row["capacity_kg"] for row in rows)}
