"""Insert native Spotlight Lighting Devices from an exact drawing symbol."""

from __future__ import annotations

import math
import re
from importlib.resources import files

from mcp.server.mcpserver.exceptions import ToolError

from vwmcp import app, calls
from vwmcp.app import WRITE, mcp
from vwmcp.client import BridgeError, BridgeTimeout, TriggerError
from vwmcp.operation import operation


def _placement_call(bridge, fn: str, **kwargs):
    package = files("vwmcp")
    source = "\n".join(package.joinpath(part).read_text(encoding="utf-8")
                       for part in ("symbol_batch.py", "lighting_insert.py"))
    return calls.call_with_source(bridge, source, fn, **kwargs)


def _placement_may_have_written(bridge, error):
    if isinstance(error, calls.VWError):
        return "fixture_rollback_incomplete" in str(error)
    if not isinstance(error, (BridgeTimeout, TriggerError)):
        return False
    last_id = re.search(r"[0-9]{20}-[0-9]+-[0-9]{6,}", str(error))
    if last_id is None:
        return True
    try:
        return bridge.job_status(last_id[0]).get("state") != "not_run"
    except (OSError, ValueError):
        return True


@mcp.tool(annotations=WRITE)
@operation(write=True)
def vw_insert_lighting_devices(
    symbol: str,
    positions: list[tuple[float, float]],
    rotation: float = 0.0,
    layer: str | None = None,
    class_name: str | None = None,
    z: float | None = None,
    position: str | None = None,
    start_unit: int | None = 1,
    channel: int | None = None,
    purpose: str | None = None,
) -> dict:
    """Place 1–100 Lighting Devices from an exact fixture symbol already in the drawing.

    Import the symbol first. It must have a Light Info Record. Supply distinct
    XY coordinates in document units, in unit/channel order. Units and channels
    increment by one from the supplied starting numbers. Rotation is in degrees.
    `position` is the Spotlight Position field. Set `z` explicitly in document
    units for trim height. Optional layer and class must already exist. Returns
    actual values, `not_applied` for any differences, and UUIDs for one revert.
    """
    if not symbol.strip() or "\x00" in symbol:
        raise ToolError("symbol must be an exact, non-empty fixture symbol name")
    if any(value is not None and (not value.strip() or "\x00" in value)
           for value in (layer, class_name, position, purpose)):
        raise ToolError("Layer, class, position and purpose may not be blank or contain NUL characters")
    if (not 1 <= len(positions) <= 100 or any(len(point) != 2 for point in positions)
            or any(not math.isfinite(value) for point in positions for value in point)
            or len({tuple(point) for point in positions}) != len(positions)):
        raise ToolError("Specify 1 to 100 distinct, finite XY positions")
    if not math.isfinite(rotation) or (z is not None and not math.isfinite(z)):
        raise ToolError("Rotation and z must be finite")
    if (start_unit is not None and start_unit < 1) or (channel is not None and channel < 1):
        raise ToolError("Starting unit and channel numbers must be positive")

    requested = []
    for i, _ in enumerate(positions):
        fields = {}
        for name, value in (("Position", position), ("Purpose", purpose),
                            ("Unit Number", None if start_unit is None else start_unit + i),
                            ("Channel", None if channel is None else channel + i)):
            if value is not None:
                fields[name] = str(value)
        requested.append(fields)

    tool = "vw_insert_lighting_devices"
    bridge, journal = app.get_bridge(), app.get_journal()
    try:
        result = _placement_call(
            bridge, "insert_lighting_batch", symbol=symbol, positions=positions, rotation=rotation,
            layer=layer, class_name=class_name, z=z, fields=requested,
        )
    except (calls.VWError, BridgeError) as error:
        if _placement_may_have_written(bridge, error):
            # A timeout can complete later. Keep the prior write behind an undo barrier.
            journal.record(bridge.bound_document, tool, None)
        raise ToolError(str(error)) from error

    uuids = [row["uuid"] for row in result["devices"]]
    journal.record(result.pop("document"), tool, [{"op": "created", "uuid": uuid} for uuid in uuids])
    try:
        actual = _placement_call(bridge, "verify_lighting_batch", uuids=uuids, class_name=class_name)
    except (calls.VWError, BridgeError) as error:
        result["verification_error"] = str(error)
        return result

    not_applied = []
    for row, fields, (x, y) in zip(actual, requested, positions):
        differences = {name: {"requested": value, "actual": row[name]}
                       for name, value in fields.items() if row[name].strip() != value.strip()}
        if row["Symbol Name"] != symbol:
            differences["Symbol Name"] = {"requested": symbol, "actual": row["Symbol Name"]}
        if class_name is not None and row["class"] != class_name:
            differences["class"] = {"requested": class_name, "actual": row["class"]}
        coordinates = {"x": x, "y": y}
        if z is not None:
            coordinates["z"] = z
        for name, value in coordinates.items():
            if not math.isclose(row[name], value, rel_tol=0, abs_tol=0.0001):
                differences[name] = {"requested": value, "actual": row[name]}
        if differences:
            not_applied.append({"uuid": row["uuid"], "fields": differences})
    return dict(result, devices=actual, not_applied=not_applied)
