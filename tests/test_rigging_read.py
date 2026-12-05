import ast

import pytest
import vwmcp_bridge
from mcp.server.mcpserver.exceptions import ToolError

from vwmcp import app
from vwmcp.client import Bridge
from vwmcp.operation import writing
from vwmcp.tools import rigging


@pytest.fixture
def rigging_bridge(root, fake_vs, monkeypatch):
    rows = {
        1: {"Length": "2.5 m", "Weight": "12000", "TrussSystem": "T2",
            "C_START_UUID": "", "Symbol": "F34", "PositionName": "FOH"},
        2: {"Length": "3' 2 1/2\"", "Weight": "16000", "TrussSystem": "T2",
            "C_START_UUID": "u1", "Symbol": "F34", "PositionName": "FOH"},
        3: {"Length": "1 m", "Weight": "", "TrussSystem": "T10",
            "C_START_UUID": "u3", "Symbol": "F34"},
        4: {"Location": "FOH", "HoistID": "M1", "Capacity": "500000",
            "DistanceFromLow": "8000", "HoistPos": "Hoist Down"},
        5: {"Location": "Stage", "HoistID": "M2"},
    }
    plugins = {h: "TrussItem" if h <= 3 else "BrxHoist" for h in rows}

    def for_each(callback, criteria):
        for handle in (2, 1, 3, 5, 4):
            if criteria == "(PON='%s')" % plugins[handle]:
                callback(handle)

    fake_vs.ForEachObject = for_each
    fake_vs.GetFPathName = lambda: "/projects/Plot.vwx"
    fake_vs.GetLayer = lambda h: "Rigging" if h != 5 else "Other"
    fake_vs.GetLName = lambda h: h
    fake_vs.GetName = lambda h: plugins[h - 100]
    fake_vs.GetTypeN = lambda _h: 86
    fake_vs.GetParametricRecord = lambda h: h + 100
    fake_vs.GetRField = lambda h, _plugin, key: rows[h].get(key, "")
    fake_vs.GetClass = lambda _h: "Gear"
    fake_vs.GetObjectUuid = lambda h: f"u{h}"
    fake_vs.GetUnits = lambda: (0, 0, 0, 25.4)
    fake_vs.Get3DCntr = lambda h: ((100 * h, 50), 1000)
    fake_vs.Get3DInfo = lambda _h: (30, 40, 50)
    fake_vs.GetSymLoc = lambda _h: (10, 20)

    def trigger():
        assert not writing.get()
        fake_vs.calls.append(True)
        vwmcp_bridge.run_pending(root, vs_module=fake_vs)

    bridge = Bridge(root=root, trigger=trigger)
    monkeypatch.setattr(app, "get_bridge", lambda: bridge)
    ast.parse(rigging.RIGGING_SOURCE, feature_version=(3, 9))
    return bridge, fake_vs


def test_truss_follows_chain_and_marks_cycle_with_unknown_weight(rigging_bridge):
    _, vs = rigging_bridge
    report = rigging.vw_list_truss(layer="Rigging")
    assert report["document"] == "/projects/Plot.vwx" and report["total_pieces"] == 3
    first, second = report["runs"]
    assert first["system"] == "T2" and first["linked"]
    assert first["total_weight_kg"] == 28
    assert first["total_length"] == pytest.approx(2500 + 38.5 * 25.4)
    assert first["bbox"] == [[80, 35], [220, 65]]
    assert [piece["uuid"] for piece in first["pieces"]] == ["u1", "u2"]
    assert not second["linked"] and second["total_weight_kg"] is None
    assert vs.calls == [True]


def test_hoist_inventory_filters_and_checks_bound_path(rigging_bridge):
    bridge, _ = rigging_bridge
    report = rigging.vw_list_hoists(location="foh", layer="Rigging")
    assert report["count"] == 1
    assert report["total_capacity_kg"] == 500
    hoist = report["hoists"][0]
    assert (hoist["uuid"], hoist["id"], hoist["capacity_kg"]) == ("u4", "M1", 500)
    assert hoist["direction"] == "down" and hoist["hook_height_mm"] == 8000
    assert rigging.vw_list_hoists(layer="Other")["hoists"][0]["capacity_kg"] is None
    assert rigging.vw_list_hoists()["total_capacity_kg"] is None

    bridge.bound_document = "/other/Plot.vwx"
    with pytest.raises(ToolError, match="wrong_document"):
        rigging.vw_list_hoists()
