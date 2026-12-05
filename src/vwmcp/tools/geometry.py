"""Read geometry in one serialized job without editing the active document."""

from __future__ import annotations

import json
from collections import Counter
from importlib import resources
from pathlib import Path

from mcp.server.mcpserver.exceptions import ToolError

from vwmcp import app, calls
from vwmcp.app import READ, mcp
from vwmcp.operation import operation


GEOMETRY_SOURCE = resources.files("vwmcp").joinpath("geometry_read.py").read_text(encoding="utf-8")


@mcp.tool(annotations=READ)
@operation()
def vw_export_geometry(
    layer: str | None = None,
    classes: list[str] | None = None,
    out_path: str | None = None,
    limit: int = 1000,
    digits: int = 4,
    attributes: bool = False,
) -> dict:
    """Read one layer in document units, descending into groups.

    Lines, polygons and polylines carry vertices along with supported arc,
    dimension and text data. Other objects, including extrusions and plug-in
    objects, have view-dependent bounds only. Reports if a size limit was hit.
    Defaults to the active layer, checks the bound document when present, and
    optionally exports to a new local .json file instead of returning objects.
    """
    if not 1 <= limit <= 5000 or not 0 <= digits <= 8:
        raise ToolError("limit must be 1–5000 and digits must be 0–8")
    destination = Path(out_path).expanduser() if out_path is not None else None
    if destination is not None and (not destination.is_absolute() or destination.suffix.lower() != ".json"):
        raise ToolError("out_path must be an absolute path to a new .json file")
    bridge = app.get_bridge()
    params = {
        "layer": layer, "classes": classes, "limit": limit, "digits": digits,
        "attributes": attributes, "expected_document": bridge.bound_document,
    }
    code = (
        calls.VWLIB_SOURCE + "\n" + GEOMETRY_SOURCE + "\nimport json as _geometry_json\n"
        + "result = export_geometry(**_geometry_json.loads(" + repr(json.dumps(params)) + "))\n"
    )
    report = calls.raise_for_result(bridge.run(code))["value"]
    if destination is None:
        return report
    try:
        with destination.open("x", encoding="utf-8") as output:
            json.dump(report, output, ensure_ascii=False, indent=1)
    except OSError as error:
        raise ToolError(f"Could not write the geometry JSON: {error}") from error
    objects = report.pop("objects")
    return dict(report, path=str(destination), count=len(objects),
                by_type=dict(Counter(item["type"] for item in objects)),
                by_class=dict(Counter(item["class"] for item in objects)))
