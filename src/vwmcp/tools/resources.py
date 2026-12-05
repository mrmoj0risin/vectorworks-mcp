"""Browse downloaded Vectorworks libraries and import exact resources."""
from __future__ import annotations

from typing import Literal

from mcp.server.mcpserver.exceptions import ToolError

from vwmcp import app, library
from vwmcp.app import READ, WRITE, mcp, vw
from vwmcp.operation import operation


def _source(path: str) -> str:
    try:
        return library.local_library_file(path)
    except ValueError as error:
        raise ToolError(str(error)) from error


@mcp.tool(annotations=READ)
@operation()
def vw_list_library(
    query: str = "",
    path: str | None = None,
    name_contains: str | None = None,
    type_code: Literal[16, 47] = 16,
    limit: int = 200,
) -> dict:
    """Find downloaded library files by path keywords, or list resources in one file.

    Pass the resulting absolute path to list exact names (16: symbols/styles,
    47: record formats). Results cover installed content only; no online search.
    """
    if not 1 <= limit <= 1000:
        raise ToolError("limit must be between 1 and 1000")
    if path is None:
        files = library.find_library_files(query, limit=limit)
        return {"source": "downloaded_libraries", "count": len(files), "files": files}
    return vw("library_resources", path=_source(path), type_code=type_code,
              name_contains=name_contains, limit=limit)


@mcp.tool(annotations=WRITE)
@operation(write=True)
def vw_import_resource(path: str, name: str, type_code: Literal[16, 47] = 16) -> dict:
    """Import an exact resource from a downloaded library into the bound project.

    Existing resources are never replaced. Import adds the resource definition;
    use vw_insert_symbol separately to place a symbol. Dependencies may arrive
    too, so the import is a barrier in the MCP revert journal.
    """
    source = _source(path)
    bound_document = app.get_bridge().bound_document
    app.get_journal().record(bound_document, "vw_import_resource", None)
    return vw("import_library_resource", path=source, name=name, type_code=type_code)
