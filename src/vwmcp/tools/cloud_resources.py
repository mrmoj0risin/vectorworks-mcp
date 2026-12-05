"""Use Vectorworks' native Resource Manager catalog and importer."""

from __future__ import annotations

import math
from importlib import resources

from mcp.server.mcpserver.exceptions import ToolError

from vwmcp import app, calls, library
from vwmcp.app import READ, WRITE, mcp, vw
from vwmcp.operation import operation


def _required_text(value: str, label: str) -> None:
    if not value.strip() or "\x00" in value:
        raise ToolError(f"{label} must be non-empty and contain no NUL characters")


def _catalog_request(operation_name: str, **data) -> dict:
    root = app.get_bridge().root.resolve()
    return vw(
        "native_resource_manager",
        request_root=str(root),
        request={"operation": operation_name, "type_code": 16, **data},
    )


@mcp.tool(annotations=READ)
@operation()
def vw_search_resource_manager(query: str) -> dict:
    """Search Vectorworks Resource Manager for symbols, including online libraries.

    Requires the native MCP Resource Manager command. Returns source paths
    for selecting an exact match in vw_import_cloud_symbol.
    """
    _required_text(query, "query")
    return _catalog_request("search", query=query)


@mcp.tool(annotations=WRITE)
@operation(write=True)
def vw_import_cloud_symbol(
    name: str,
    file_path: str,
    positions: list[tuple[float, float]] | None = None,
    layer: str | None = None,
    require_download: bool = False,
) -> dict:
    """Download a selected Resource Manager symbol library and import its exact symbol.

    Use name and file_path from vw_search_resource_manager. Set require_download
    to require a previously uncached online selection. Optionally place the
    symbol at distinct XY positions in document units on the specified layer.
    Existing definitions are not replaced.
    """
    _required_text(name, "name")
    _required_text(file_path, "file_path")
    if layer is not None:
        _required_text(layer, "layer")
    if positions is not None and (
        not 1 <= len(positions) <= 100
        or len({tuple(position) for position in positions}) != len(positions)
        or any(len(position) != 2 or not all(math.isfinite(v) for v in position) for position in positions)
    ):
        raise ToolError("Specify 1 to 100 distinct, finite XY positions")

    found = _catalog_request("download", name=name, file_path=file_path)
    if (
        found.get("name") != name or found.get("type_code") != 16
        or not isinstance(found.get("path"), str) or type(found.get("was_online")) is not bool
    ):
        raise ToolError("The native catalog returned a different resource or an invalid source")
    if require_download and not found["was_online"]:
        raise ToolError("The selected library was already local; the cloud download was not exercised")
    try:
        local_path = library.local_library_file(found["path"])
    except ValueError as error:
        raise ToolError(str(error)) from error

    bridge = app.get_bridge()
    journal = app.get_journal()
    # Record before dispatch. An in-app timeout or import error can still
    # leave dependent resources in the document.
    journal.record(bridge.bound_document, "vw_import_cloud_symbol", None)
    result = vw("import_library_resource", path=local_path, name=name, type_code=16)
    if positions is not None:
        placement_source = resources.files("vwmcp").joinpath("symbol_batch.py").read_text(encoding="utf-8")
        placed = calls.call_with_source(
            bridge, placement_source, "place_exact_symbol", name=name, positions=positions, layer=layer
        )
        instances = placed["instances"]
        journal.record(bridge.bound_document, "vw_import_cloud_symbol_placement",
                       [{"op": "created", "uuid": item["uuid"]} for item in instances])
        result.update(instances=instances, layer=placed["layer"])
    result["downloaded_from_cloud"] = found["was_online"]
    return result
