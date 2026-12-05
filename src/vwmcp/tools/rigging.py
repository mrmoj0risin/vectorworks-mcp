"""Read-only Braceworks inventories."""

from __future__ import annotations

import json
from importlib import resources

from vwmcp import app, calls
from vwmcp.app import READ, mcp
from vwmcp.operation import operation

RIGGING_SOURCE = resources.files("vwmcp").joinpath("rigging_read.py").read_text(encoding="utf-8")


def _inventory(helper: str, **params: str | None) -> dict:
    bridge = app.get_bridge()
    params["expected_document"] = bridge.bound_document
    payload = repr(json.dumps(params))
    code = (
        calls.VWLIB_SOURCE + "\n" + RIGGING_SOURCE
        + "\nimport json as _rigging_json\n"
        + f"result = {helper}(**_rigging_json.loads({payload}))\n"
    )
    return calls.raise_for_result(bridge.run(code))["value"]


@mcp.tool(annotations=READ)
@operation()
def vw_list_truss(system: str | None = None, layer: str | None = None) -> dict:
    """List Braceworks TrussItem records by system, following their chain.

    Filter by exact system or design layer. Lengths, centers, and extents
    use document units. Weight and links reflect record data only; this tool
    does not run a Braceworks structural calculation.
    """
    return _inventory("list_truss", system=system, layer=layer)


@mcp.tool(annotations=READ)
@operation()
def vw_list_hoists(location: str | None = None, layer: str | None = None) -> dict:
    """List Braceworks BrxHoist records and nominal capacities for paperwork.

    Filter by location (case-insensitive) or exact layer. Total capacity is
    the arithmetic sum of nominal record values, for inventory only.
    """
    return _inventory("list_hoists", location=location, layer=layer)
