"""Read-only Spotlight MVR export preflight."""

from __future__ import annotations

from vwmcp import app, calls, mvr
from vwmcp.app import READ, mcp
from vwmcp.operation import operation


MVR_FIELDS = mvr.FIELDS + ["GDTF Fixture Mode", "GDTF Fixture Type ID", "Device Type"]
SNAPSHOT_CODE = """
def mvr_snapshot():
    handles = lighting_devices()
    available_fields = set()
    if handles:
        record = vs.GetParametricRecord(handles[0])
        if not _is_nil(record):
            available_fields = set(_str(vs.GetFldName(record, index))
                                   for index in range(1, vs.NumFields(record) + 1))
    fields = [field for field in mvr_fields if field in available_fields]
    rows = [ld_row(h, fields) for h in handles]
    positions = []
    for h in all_objects("(T=86)"):
        plugin = pio_name(h)
        if plugin in POSITION_PLUGINS:
            positions.append(_str(vs.GetRField(h, plugin, POSITION_PLUGINS[plugin])))
    symbols = {}
    for name in sorted(set(row.get("Symbol Name", "") for row in rows) - {""}):
        h = vs.GetObject(name)
        if not _is_nil(h) and vs.GetTypeN(h) == 16:
            symbols[name] = {"type": vs.GetSymbolType(h)}
    return {"document": current_document(), "fields": fields, "devices": rows,
            "positions": positions, "symbols": symbols}

result = mvr_snapshot()
"""


def _snapshot() -> dict:
    code = calls.VWLIB_SOURCE + "\nmvr_fields = " + repr(MVR_FIELDS) + "\n" + SNAPSHOT_CODE
    return calls.raise_for_result(app.get_bridge().run(code))["value"]


@mcp.tool(annotations=READ)
@operation()
def vw_mvr_check(position: str | None = None) -> dict:
    """Preflight Spotlight data before exporting MVR via the Vectorworks menu.

    Checks GDTF links, fixture IDs, DMX assignments and overlaps, hanging
    positions and fixture geometry. A position limits device checks to that
    exact name; omit it to catch conflicts across positions. No export or
    document changes are made.
    """
    data = _snapshot()
    data["gdtf_id_unused"] = mvr.gdtf_id_unused(data["devices"], set(data.get("fields", [])))
    if position is not None:
        data["devices"] = [row for row in data["devices"] if row.get("Position") == position]
    result = mvr.run_checks(data)
    result["document"] = data.get("document", "")
    return result
