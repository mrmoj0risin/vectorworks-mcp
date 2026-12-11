"""Import a channel hookup through the guarded Spotlight bulk editor."""

from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path
from typing import Literal

from mcp.server.mcpserver.exceptions import ToolError

from vwmcp import app, calls, mvr
from vwmcp.app import WRITE, mcp
from vwmcp.operation import operation
from vwmcp.tools import spotlight

KEY_FIELDS = {
    "channel": ("Channel",),
    "unit_number": ("Unit Number",),
    "position+unit_number": ("Position", "Unit Number"),
}
ALIASES = {
    "addr": "UniverseAddress", "address": "UniverseAddress", "dmx": "UniverseAddress",
    "universe/address": "UniverseAddress", "unit": "Unit Number", "unit #": "Unit Number",
    "u#": "Unit Number", "ch": "Channel", "chan": "Channel", "inst": "Inst Type",
    "instrument": "Inst Type", "type": "Inst Type", "gel": "Color", "gobo": "Template",
    "dim": "Dimmer", "circuit": "Circuit Number", "pos": "Position", "watt": "Wattage",
    "watts": "Wattage",
}
SPLIT_ADDRESS_FIELDS = {"Universe", "DMX Address"}
ADDRESS_FIELDS = SPLIT_ADDRESS_FIELDS | {"UniverseAddress", "Absolute Address"}

SNAPSHOT_SOURCE = """
def hookup_snapshot(key_fields):
    return {
        "document": current_document(),
        "fields": ld_field_names(),
        "devices": [ld_row(h, key_fields + ["UniverseAddress"]) for h in lighting_devices()],
    }
"""


def _read_table(path: str) -> tuple[list[str], list[tuple[int, list[str]]]]:
    source = Path(path).expanduser()
    suffix = source.suffix.lower()
    if suffix not in (".csv", ".tsv"):
        raise ToolError("Export the hookup as a .csv or .tsv file first")
    try:
        with source.open(encoding="utf-8-sig", newline="") as stream:
            delimiter = "\t" if suffix == ".tsv" else ","
            if suffix == ".csv":
                try:
                    delimiter = csv.Sniffer().sniff(stream.readline(), delimiters=",;").delimiter
                except csv.Error:
                    pass
                stream.seek(0)
            reader = csv.reader(stream, delimiter=delimiter, strict=True)
            headers = [header.strip() for header in next(reader, [])]
            if not headers or not all(headers):
                raise ToolError("The hookup needs a non-empty header for each column")
            if len({header.casefold() for header in headers}) != len(headers):
                raise ToolError("The hookup contains duplicate column headers")
            rows = []
            while True:
                line = reader.line_num + 1
                row = next(reader, None)
                if row is None:
                    break
                if len(row) > len(headers):
                    raise ToolError(f"Line {line} has more cells than the header")
                rows.append((line, [cell.strip() for cell in row]))
    except (OSError, UnicodeError, csv.Error) as error:
        raise ToolError(f"Could not read the hookup: {error}") from error
    return headers, rows


def _match_columns(headers: list[str], known_fields: list[str], column_map: dict[str, str]) -> dict[str, str]:
    known = {field.casefold(): field for field in known_fields}
    overrides = {header.strip().casefold(): target.strip() for header, target in column_map.items()}
    if len(overrides) != len(column_map):
        raise ToolError("column_map contains duplicate source headers")
    unknown = overrides.keys() - {header.casefold() for header in headers}
    if unknown:
        raise ToolError(f"column_map references absent columns: {', '.join(sorted(unknown))}")
    mapped = {}
    for header in headers:
        folded = header.casefold()
        if folded in overrides:
            field = known.get(overrides[folded].casefold())
            if not field:
                raise ToolError(f"Unknown Lighting Device field for {header!r}: {overrides[folded]!r}")
        else:
            field = known.get(folded) or known.get(ALIASES.get(folded, "").casefold())
        if field:
            mapped[header] = field
    if len(set(mapped.values())) != len(mapped):
        raise ToolError("Multiple hookup columns map to the same Lighting Device field")
    return mapped


def _normalize_address(fields: dict[str, str], current: str, line: int) -> None:
    address_fields = ADDRESS_FIELDS & fields.keys()
    if not address_fields:
        return
    if len(address_fields) > 1 and address_fields != SPLIT_ADDRESS_FIELDS:
        raise ToolError(f"Line {line} supplies conflicting DMX address columns")

    if "Absolute Address" in address_fields:
        absolute = fields["Absolute Address"]
        try:
            value = int(absolute) if absolute.isdecimal() else -1
        except ValueError:
            value = -1
        if value < 0:
            raise ToolError(f"Line {line} has an invalid Absolute Address: {absolute!r}")
        universe, address = divmod(value - 1, 512)
        combined = f"{universe + 1}/{address + 1}" if value else "0/0"
    elif "UniverseAddress" in address_fields:
        combined = fields["UniverseAddress"]
    else:
        universe, _, address = current.partition("/")
        combined = f"{fields.get('Universe', universe)}/{fields.get('DMX Address', address)}"

    try:
        parsed = mvr.parse_address(combined)
    except ValueError:
        parsed = None
    if parsed and parsed[1] <= 512:
        combined = f"{parsed[0]}/{parsed[1]}"
    elif [part.strip() for part in combined.split("/")] == ["0", "0"]:
        combined = "0/0"
    else:
        raise ToolError(f"Line {line} has an invalid DMX address {combined!r}; use universe/1–512 or 0/0")

    # Journal and verify the authoritative record field instead of derived fields.
    for field in address_fields:
        del fields[field]
    fields["UniverseAddress"] = combined


def _plan(path: str, key: str, column_map: dict[str, str] | None) -> dict:
    headers, rows = _read_table(path)
    key_fields = KEY_FIELDS[key]
    snapshot = calls.call_with_source(app.get_bridge(), SNAPSHOT_SOURCE, "hookup_snapshot", key_fields=key_fields)
    if not snapshot["devices"]:
        raise ToolError("The active document contains no Lighting Devices")
    mapped = _match_columns(headers, snapshot["fields"], column_map or {})
    missing = set(key_fields) - set(mapped.values())
    if missing:
        raise ToolError(f"The hookup has no column for {', '.join(sorted(missing))}")

    devices = defaultdict(list)
    for device in snapshot["devices"]:
        devices[tuple(device[field] for field in key_fields)].append(device)

    updates, skipped = [], 0
    seen = {}
    for line, row in rows:
        values = {mapped[header]: value for header, value in zip(headers, row) if header in mapped}
        fields = {field: value for field, value in values.items() if field not in key_fields and value}
        if not fields:
            skipped += 1
            continue
        selector = tuple(values.get(field, "") for field in key_fields)
        if not all(selector):
            raise ToolError(f"Line {line} has changes but is missing a fixture key")
        matches = devices[selector]
        if len(matches) != 1:
            raise ToolError(f"Line {line}: key {selector!r} matches {len(matches)} Lighting Devices")
        (device,) = matches
        uuid = device["uuid"]
        if uuid in seen:
            raise ToolError(f"Lines {seen[uuid]} and {line} both edit Lighting Device {uuid}")
        _normalize_address(fields, device["UniverseAddress"], line)
        seen[uuid] = line
        updates.append({"uuid": uuid, "line": line, "key": dict(zip(key_fields, selector)), "fields": fields})

    return {
        "document": snapshot["document"],
        "rows": len(rows),
        "skipped_rows": skipped,
        "ignored_columns": [header for header in headers if header not in mapped],
        "updates": updates,
    }


_preview = operation()(_plan)


@operation(write=True)
def _apply(path: str, key: str, column_map: dict[str, str] | None) -> dict:
    plan = _plan(path, key, column_map)
    if not plan["updates"]:
        raise ToolError("The hookup contains no changes to apply")
    updates = [{"uuid": row["uuid"], "fields": row["fields"]} for row in plan["updates"]]
    return {**plan, "result": spotlight.vw_set_lighting_device_fields(updates)}


@mcp.tool(annotations=WRITE)
def vw_import_hookup(
    path: str,
    key: Literal["channel", "unit_number", "position+unit_number"] = "channel",
    column_map: dict[str, str] | None = None,
    dry_run: bool = True,
) -> dict:
    """Preview or apply a UTF-8 CSV/TSV hookup in the active Spotlight drawing.

    Headers are case-insensitive. Common aliases include Unit, Ch, Pos, Gel,
    and Address (UniverseAddress, e.g. 2/101). Use column_map to map a sheet
    header to a Lighting Device field. Blank cells leave values unchanged.
    DMX addresses are validated and written through UniverseAddress.
    Rows with edits need a unique match in the drawing and may edit a fixture
    only once. The default preview returns matched UUIDs and planned fields.
    Apply needs a bound drawing, rechecks all matches, journals the edit and
    reads back the result. Inspect not_applied for Spotlight overrides.
    """
    if dry_run:
        return {"dry_run": True, **_preview(path, key, column_map)}
    return {"dry_run": False, **_apply(path, key, column_map)}
