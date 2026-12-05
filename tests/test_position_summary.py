"""Run the upstream position summary port through the fork's real job bridge."""

import ast

import pytest
import vwmcp_bridge
from mcp.server.mcpserver.exceptions import ToolError

from vwmcp import app, position_summary
from vwmcp.client import Bridge


@pytest.fixture
def positions_bridge(root, fake_vs, monkeypatch):
    fields = {
        1: ("LX 2", "10", "101", "Spot", "Key", "14/7"),
        2: ("LX 2", "2", "120", "Wash", "Fill", "14/0"),
        3: ("LX 10", "7", "unassigned", "Spot", "", "15/1"),
        4: ("", "9", "90", "Hazer", "", "1/1"),
    }
    field_names = ("Position", "Unit Number", "Channel", "Inst Type", "Purpose", "UniverseAddress")
    records = {handle: dict(zip(field_names, values)) for handle, values in fields.items()}
    records[5] = {"Position Name": "LX 2"}
    fake_vs.GetFPathName = lambda: "/project-a/Plot.vwx"
    fake_vs.GetTypeN = lambda _handle: 86
    fake_vs.GetRField = lambda handle, _record, name: records[handle].get(name, "")
    fake_vs.GetParametricRecord = lambda handle: "Hanging Position" if handle == 5 else "Lighting Device"
    fake_vs.GetName = lambda record: record
    fake_vs.GetObjectUuid = lambda handle: f"object-{handle}"
    fake_vs.GetLayer = lambda _handle: 7
    fake_vs.GetLName = lambda _handle: "Lighting"
    fake_vs.GetClass = lambda _handle: "Lighting-Device"
    visits = {"(PON='Lighting Device')": (1, 2, 3, 4), "(T=86)": (1, 2, 3, 4, 5)}

    def for_each(visitor, criteria):
        fake_vs.calls.append(criteria)
        for handle in visits[criteria]:
            visitor(handle)

    fake_vs.ForEachObject = for_each
    bridge = Bridge(root=root, trigger=lambda: vwmcp_bridge.run_pending(root, vs_module=fake_vs))
    monkeypatch.setattr(app, "get_bridge", lambda: bridge)
    ast.parse(position_summary.POSITION_SOURCE, feature_version=(3, 9))
    return bridge, fake_vs


def test_position_summary_preserves_details_and_reports_orphans(positions_bridge):
    _, vs = positions_bridge
    result = position_summary.read_positions(True)
    assert [item["name"] for item in result["by_name"]] == ["LX 2", "LX 10"]
    first, orphan = result["by_name"]
    assert first == {
        "name": "LX 2", "has_object": True, "device_count": 2,
        "inst_types": {"Spot": 1, "Wash": 1}, "universes": [14],
        "channels": [101, 120], "unpatched": 1,
    }
    assert not orphan["has_object"] and orphan["channels"] is None
    assert orphan["universes"] == [15]
    assert result["unassigned_device_count"] == 1
    assert result["device_positions_without_object"] == {"LX 10": 1}
    assert [row["Unit Number"] for row in result["positions"][0]["devices"]] == ["2", "10"]
    assert vs.calls == ["(PON='Lighting Device')", "(T=86)"]


def test_position_summary_checks_bound_path_and_can_omit_device_details(positions_bridge):
    bridge, vs = positions_bridge
    assert "devices" not in position_summary.read_positions(False)["positions"][0]
    assert position_summary.read_positions(False)["by_name"][0]["device_count"] == 2
    calls = vs.calls[:]
    bridge.bound_document = "/project-b/Plot.vwx"
    with pytest.raises(ToolError, match="wrong_document"):
        position_summary.read_positions(False)
    assert vs.calls == calls
