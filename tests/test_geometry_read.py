import ast
import json

import pytest
import vwmcp_bridge
from mcp.server.mcpserver.exceptions import ToolError

from vwmcp import app
from vwmcp.client import Bridge
from vwmcp.operation import writing
from vwmcp.tools import geometry


@pytest.fixture
def geometry_bridge(root, fake_vs, monkeypatch):
    fake_vs.GetFPathName = lambda: "/projects/Plot.vwx"
    fake_vs.ActLayer = lambda: 10
    fake_vs.GetLayerByName = lambda name: 10 if name == "Test" else 0
    fake_vs.GetLName = lambda _handle: "Test"
    fake_vs.FInLayer = lambda _layer: 1
    fake_vs.FInGroup = lambda _group: 2
    fake_vs.NextObj = {1: 4, 2: 3, 3: 0, 4: 0}.__getitem__
    fake_vs.GetTypeN = {1: 11, 2: 2, 3: 21, 4: 24}.__getitem__
    fake_vs.GetObjectUuid = lambda h: f"object-{h}"
    fake_vs.GetClass = {2: "Edge", 3: "Edge", 4: "Deck"}.__getitem__
    fake_vs.GetSegPt1 = lambda _handle: (1.23456, 2)
    fake_vs.GetSegPt2 = lambda _handle: (3, 4)
    fake_vs.GetVertNum = lambda _handle: 2
    fake_vs.GetPolylineVertex = lambda _handle, index: ((index, -index), index - 1, 2.5)
    fake_vs.GetBBox = lambda _handle: ((2, 1), (1, 3))

    def trigger():
        assert not writing.get()
        fake_vs.calls.append(True)
        vwmcp_bridge.run_pending(root, vs_module=fake_vs)

    bridge = Bridge(root=root, trigger=trigger)
    monkeypatch.setattr(app, "get_bridge", lambda: bridge)
    ast.parse(geometry.GEOMETRY_SOURCE, feature_version=(3, 9))
    return bridge, fake_vs


def test_geometry_follows_groups_and_marks_view_bounds(geometry_bridge):
    _, vs = geometry_bridge
    result = geometry.vw_export_geometry(layer="Test")
    assert result["document"] == "/projects/Plot.vwx"
    assert result["layer"] == "Test" and not result["truncated"]
    line, path, deck = result["objects"]
    assert line["group"] == path["group"] == "object-1"
    assert line["points"] == [[1.2346, 2], [3, 4]]
    assert path["points"] == [[1, -1], [2, -2]]
    assert path["vertex_types"] == [0, 1]
    assert deck["geometry"] == "view_bounds" and deck["bbox_view"] == [[1, 1], [2, 3]]
    assert vs.calls == [True]


def test_geometry_reports_limits_and_checks_bound_path(geometry_bridge):
    bridge, vs = geometry_bridge
    result = geometry.vw_export_geometry(classes=["Edge"], limit=1)
    assert [item["uuid"] for item in result["objects"]] == ["object-2"]
    assert result["truncated_reason"] == "object_limit"

    vs.GetVertNum = lambda _handle: 20001
    vs.GetPolylineVertex = lambda *_args: pytest.fail("vertex limit must be checked before reading")
    assert geometry.vw_export_geometry()["truncated_reason"] == "vertex_limit"

    vs.NextObj = lambda handle: handle
    with pytest.raises(ToolError, match="same handle twice"):
        geometry.vw_export_geometry(classes=["Missing"])

    bridge.bound_document = "/other/Plot.vwx"
    vs.ActLayer = lambda: pytest.fail("geometry must not be read from another document")
    with pytest.raises(ToolError, match="wrong_document"):
        geometry.vw_export_geometry()


def test_geometry_export_writes_only_new_json(geometry_bridge, tmp_path):
    destination = tmp_path / "geometry.json"
    summary = geometry.vw_export_geometry(classes=["Deck"], out_path=str(destination))
    assert summary["count"] == 1 and summary["by_class"] == {"Deck": 1}
    assert json.loads(destination.read_text())["objects"][0]["uuid"] == "object-4"
    with pytest.raises(ToolError, match="Could not write"):
        geometry.vw_export_geometry(classes=["Edge"], out_path=str(destination))
    assert json.loads(destination.read_text())["objects"][0]["uuid"] == "object-4"
    with pytest.raises(ToolError, match="new .json file"):
        geometry.vw_export_geometry(out_path=str(tmp_path / "project.vwx"))
