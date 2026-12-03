"""Generic Vectorworks tools: session, document, objects, records, symbols."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any, Literal

from mcp.server.mcpserver.exceptions import ToolError

from vwmcp.operation import operation
from vwmcp import app, vslint
from vwmcp.app import READ, WRITE, mcp, vw
from vwmcp.client import BridgeError
from vwmcp.journal import JournalError

PING_CODE = """
v = vs.GetVersionEx()
result = {"version": "%d.%d.%d" % tuple(v[:3]), "build": v[-1], "document": vs.GetFName()}
"""

LOOKUP_CODE = """
import json as _json
_q = _json.loads(%r)
_words = _q["query"].lower().split()
_hits = []
for _n in dir(vs):
    if _n.startswith("_"):
        continue
    _doc = getattr(getattr(vs, _n), "__doc__", None) or ""
    _hay = (_n + " " + _doc).lower()
    if all(w in _hay for w in _words):
        _score = sum(w in _n.lower() for w in _words)
        _hits.append((-_score, _n, _doc))
_hits.sort()
result = [{"name": n, "doc": d} for _, n, d in _hits[: _q["limit"]]]
"""


def _run_raw(code: str) -> dict:
    try:
        return app.get_bridge().run(code)
    except BridgeError as e:
        raise ToolError(str(e)) from e


def _handle_loop_problem(code: str) -> tuple[int, str] | None:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        # Preserve vw_exec_python's existing syntax error response.
        return None

    for loop in ast.walk(tree):
        if not isinstance(loop, ast.While):
            continue
        test = loop.test
        if (
            not isinstance(test, ast.Compare)
            or not isinstance(test.left, ast.Name)
            or len(test.ops) != 1
            or not isinstance(test.ops[0], ast.IsNot)
            or not isinstance(test.comparators[0], ast.Constant)
            or test.comparators[0].value is not None
        ):
            continue

        handle = test.left.id
        for node in ast.walk(loop):
            if (
                isinstance(node, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == handle for target in node.targets)
                and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Attribute)
                and isinstance(node.value.func.value, ast.Name)
                and node.value.func.value.id == "vs"
                and node.value.func.attr == "NextObj"
            ):
                return loop.lineno, (
                    "vs.NextObj returns a "
                    f"false Handle(0) at the end. Use 'while {handle}:' and bound the traversal."
                )
    return None


@mcp.tool(annotations=READ)
@operation()
def vw_ping() -> dict:
    """Check the Vectorworks bridge: returns Vectorworks version, active document
    and bridge version. Warns if the installed bridge doesn't match this server."""
    res = _run_raw(PING_CODE)
    if not res["ok"]:
        raise ToolError(res["error"])
    out = {
        "vectorworks_version": res["value"]["version"],
        "build": res["value"]["build"],
        "document": res["value"]["document"],
        "bridge_version": res.get("bridge_version"),
    }
    warnings = []
    if out["bridge_version"] != app.EXPECTED_BRIDGE_VERSION:
        warnings.append(
            f"Installed bridge is {out['bridge_version']}, server expects "
            f"{app.EXPECTED_BRIDGE_VERSION}. Run `vwmcp install-plugin` and retry."
        )
    major = int(out["vectorworks_version"].split(".")[0])
    if major not in app.TESTED_VW_MAJORS:
        tested = ", ".join(f"Vectorworks {y}" for y in app.TESTED_VW_MAJORS.values())
        warnings.append(
            f"Vectorworks {out['vectorworks_version']} is untested (tested: {tested}). "
            "Field names and behavior may differ; verify results and save first."
        )
    if warnings:
        out["warning"] = " ".join(warnings)
    return out


@mcp.tool(annotations=WRITE)
@operation(write=True)
def vw_exec_python(code: str, modifies_document: bool = True) -> dict:
    """Run arbitrary Python inside Vectorworks with `vs` in scope.

    Returns stdout, the value of the last expression (or of a variable named
    `result`), and the traceback if it raised. Vectorworks embeds Python 3.9.
    Handles are only valid during the call; return UUIDs
    (vs.GetObjectUuid) to refer to objects later. A wrong vs.* signature can
    pop a modal "Script Errors" dialog in Vectorworks instead of raising;
    check with vw_vs_lookup first. Set modifies_document=False for read-only
    code; otherwise vw_revert_last can't step past this call.
    Test object handles for truthiness when walking with vs.NextObj.
    """
    if problem := _handle_loop_problem(code):
        line, message = problem
        raise ToolError(f"unsafe_handle_loop at line {line}: {message}")
    res = _run_raw(code)
    if modifies_document:
        app.get_journal().record(vw("current_document"), "vw_exec_python", None)
    return {k: res.get(k) for k in ("ok", "value", "stdout", "error", "traceback")}


@mcp.tool(annotations=READ)
def vw_lint(code: str, vectorworks_year: Literal[2026, 2027] = 2026) -> dict:
    """Check Python 3.9 syntax, common handle loops and known vs.* pitfalls offline.

    The bundled argument-count table is for 2027. On 2026, safety findings
    from 2027 are advisory and vw_vs_lookup gives the live function signatures.
    """
    year = str(vectorworks_year)
    report = vslint.lint(code, year=year)
    if not report["errors"] and (problem := _handle_loop_problem(code)):
        line, message = problem
        report["errors"].append({"line": line, "message": f"unsafe_handle_loop: {message}"})
    return {
        "ok": not report["errors"],
        "signature_table": vslint.load_api(year).get("vectorworks"),
        **report,
    }


@mcp.tool(annotations=READ)
@operation()
def vw_vs_lookup(query: str, limit: int = 25) -> list[dict]:
    """Search the live vs.* API (names and built-in docs) of the running
    Vectorworks, e.g. "record field", "symbol insert", "LDevice". Returns
    function names with their signature/description."""
    res = _run_raw(LOOKUP_CODE % __import__("json").dumps({"query": query, "limit": limit}))
    if not res["ok"]:
        raise ToolError(res["error"])
    return res["value"]


@mcp.tool(annotations=READ)
@operation()
def vw_document_info() -> dict:
    """Active document: name, path, units, active layer/class, counts, selection size."""
    return vw("document_info")


@mcp.tool(annotations=READ)
@operation()
def vw_list_layers() -> list[dict]:
    """All layers (design and sheet) with visibility and which one is active."""
    return vw("list_layers")


@mcp.tool(annotations=READ)
@operation()
def vw_list_classes(name_contains: str | None = None) -> list[str]:
    """All class names, optionally filtered by a case-insensitive substring."""
    return vw("list_classes", name_contains=name_contains)


@mcp.tool(annotations=READ)
@operation()
def vw_get_selection(limit: int = 500) -> list[dict]:
    """Selected objects on the active layer: uuid, type, name, class, layer,
    bbox, attached records, and symbol / plug-in name where relevant."""
    return vw("get_selection", limit=limit)


@mcp.tool(annotations=READ)
@operation()
def vw_find_objects(
    class_name: str | None = None,
    layer: str | None = None,
    object_type: str | None = None,
    plugin: str | None = None,
    record: str | None = None,
    field: str | None = None,
    value: str | None = None,
    name: str | None = None,
    limit: int = 500,
) -> list[dict]:
    """Find objects by any combination of exact class, layer, type ("Symbol",
    "Rectangle", "Plug-in Object"...), plug-in name ("Lighting Device"),
    attached record (optionally with field == value) and object name."""
    return vw(
        "find_objects", cls=class_name, layer=layer, type_=object_type, plugin=plugin,
        record=record, field=field, value=value, name=name, limit=limit,
    )


@mcp.tool(annotations=READ)
@operation()
def vw_get_record(uuid: str, record: str) -> dict[str, Any]:
    """All field values of a record (or a plug-in object's parameters, using
    its plug-in name as the record) on the object with this UUID."""
    return vw("get_record", uuid=uuid, record=record)


@mcp.tool(annotations=WRITE)
@operation(write=True)
def vw_set_record(uuid: str, record: str, values: dict[str, Any]) -> dict[str, Any]:
    """Set record fields (or plug-in parameters) on one object; unknown field
    names are rejected before anything changes. One undo step. Returns the
    record afterwards."""
    out = vw("set_record", uuid=uuid, record=record, values=values)
    app.get_journal().record(
        out["document"], "vw_set_record",
        [{"op": "fields", "uuid": uuid, "record": record, "before": out["before"]}],
    )
    return vw("get_record", uuid=uuid, record=record)


@mcp.tool(annotations=READ)
@operation()
def vw_list_symbols(
    name_contains: str | None = None, folder: str | None = None, limit: int = 1000
) -> list[dict]:
    """Symbol definitions in the document's resource list, with their folder
    path; filter by name and/or folder substring (e.g. fixture lookup)."""
    return vw("list_symbols", name_contains=name_contains, folder=folder, limit=limit)


@mcp.tool(annotations=WRITE)
@operation(write=True)
def vw_insert_symbol(
    name: str,
    x: float,
    y: float,
    z: float | None = None,
    layer: str | None = None,
    class_name: str | None = None,
    rotation: float = 0.0,
) -> dict:
    """Place a symbol from the document's resources at x, y (document units),
    optionally at height z, on a layer and in a class. One undo step."""
    info = vw(
        "insert_symbol", name=name, x=x, y=y, z=z, layer=layer, cls=class_name,
        rotation=rotation,
    )
    app.get_journal().record(
        info.pop("document"), "vw_insert_symbol", [{"op": "created", "uuid": info["uuid"]}]
    )
    return info


@mcp.tool(annotations=WRITE)
@operation(write=True)
def vw_revert_last() -> dict:
    """Undo exactly the last MCP write in the active document: restores the
    previous field values of vw_set_record / vw_set_lighting_device_fields,
    or deletes the symbol vw_insert_symbol placed. Call repeatedly to step
    further back. (Vectorworks' own Cmd-Z merges consecutive MCP edits.)
    Raw vw_exec_python edits can't be reverted this way."""
    journal = app.get_journal()
    document = vw("current_document")
    try:
        entry = journal.pop(document)
    except JournalError as e:
        raise ToolError(str(e)) from e
    try:
        result = vw("revert", ops=entry["ops"])
    except ToolError:
        journal.record(entry["document"], entry["tool"], entry["ops"])  # put it back
        raise
    return {"reverted_tool": entry["tool"], **result}


@mcp.tool(annotations=READ)
@operation()
def vw_bind_document(path: str) -> dict:
    """Bind this MCP client's writes to the full path of the active saved .vwx file.

    Switching documents requires an explicit rebind. Configure
    VWMCP_ALLOWED_PROJECT_ROOT to restrict writes to a project directory.
    """
    import os
    app.get_bridge().bound_document = None
    expected = Path(path).expanduser()
    if not expected.is_absolute() or expected.suffix.lower() != '.vwx':
        raise ToolError('invalid_project_path: use an absolute .vwx path')
    expected = expected.resolve()
    allowed = os.environ.get('VWMCP_ALLOWED_PROJECT_ROOT')
    if allowed and not expected.is_relative_to(Path(allowed).expanduser().resolve()):
        raise ToolError('project_outside_allowed_root')
    probe = _run_raw('result = vs.GetFPathName()')
    if probe.get('bridge_version') != app.EXPECTED_BRIDGE_VERSION:
        raise ToolError('bridge_version_mismatch: install the matching plugin before binding')
    if not probe["ok"]:
        raise ToolError(probe["error"])
    actual = probe["value"]
    if not actual or Path(actual).resolve() != expected:
        raise ToolError('wrong_document: open the requested saved project before binding')
    app.get_bridge().bound_document = str(expected)
    return {'bound_document': str(expected), 'write_guard': True}


def _lease_document(path: str | None = None) -> str:
    if path is not None:
        project = Path(path).expanduser()
        if not project.is_absolute() or project.suffix.lower() != ".vwx":
            raise ToolError("invalid_project_path: use an absolute .vwx path")
        return str(project.resolve())
    document = app.get_bridge().bound_document
    if not document:
        raise ToolError("document_not_bound: call vw_bind_document or supply the full project path")
    return document


@mcp.tool(annotations=WRITE)
@operation()
def vw_acquire_write_lease(duration_seconds: int = 300) -> dict:
    """Reserve writes to the bound project for this MCP session (30–3600 seconds).

    Call before the first read in a multi-step edit. Call again to renew.
    Other updated MCP sessions can read but receive project_write_reserved
    on writes. Release the lease when the edit and verification are done.
    """
    return app.get_bridge().leases.acquire(_lease_document(), duration_seconds)


@mcp.tool(annotations=READ)
@operation()
def vw_write_lease_status(path: str | None = None) -> dict:
    """Check who holds the project's write lease and when it expires, without a CAD job.

    Defaults to the bound document. An absolute .vwx path works even when
    that document is not active.
    """
    return app.get_bridge().leases.status(_lease_document(path))


@mcp.tool(annotations=WRITE)
@operation()
def vw_release_write_lease(path: str | None = None) -> dict:
    """Release this session's write lease without a CAD job.

    Defaults to the bound document. Pass the original absolute path if
    this session has switched documents.
    """
    document = _lease_document(path)
    return {"document": document, "released": app.get_bridge().leases.release(document)}


@mcp.tool(annotations=READ)
def vw_job_status(job_id: str | None = None) -> dict:
    """Inspect an MCP job after a timeout, without executing anything in Vectorworks.

    Omit the ID for the most recent stored receipt across sessions.
    Finished means the script returned. For writes, verify the document
    before considering a retry, even if the script reported an error.
    """
    try:
        return app.get_bridge().job_status(job_id)
    except BridgeError as error:
        raise ToolError(str(error)) from error


@mcp.tool(annotations=READ)
def vw_doctor() -> dict:
    """Inspect local bridge configuration without executing a CAD job.

    Reports unfinished jobs even when normal operations are blocked.
    Use vw_ping afterwards to verify the menu command and live bridge version.
    """
    import os
    from vwmcp.trigger import mac_app_uptime, DEFAULT_APP
    b = app.get_bridge()
    pending = sorted(p.stem for p in b.jobs.glob('*.running'))
    return {'server_bridge_version': app.EXPECTED_BRIDGE_VERSION,
            'app': DEFAULT_APP, 'app_uptime_seconds': mac_app_uptime(DEFAULT_APP),
            'bound_document': b.bound_document,
            'allowed_project_root': os.environ.get('VWMCP_ALLOWED_PROJECT_ROOT'),
            'unfinished_jobs': pending, 'queued_jobs': len(list(b.jobs.glob('*.json'))),
            'log_path': str(b.log_path),
            'next_step': 'Inspect unfinished jobs; do not repeat writes' if pending else 'Call vw_ping, then vw_bind_document before writing'}
