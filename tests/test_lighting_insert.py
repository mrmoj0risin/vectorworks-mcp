import ast
from importlib.resources import files

import pytest
import vwmcp_bridge
from mcp.server.mcpserver.exceptions import ToolError

from vwmcp import app
from vwmcp.client import Bridge, TriggerError
from vwmcp.journal import Journal
from vwmcp.tools.generic import vw_revert_last
from vwmcp.tools.lighting_insert import vw_insert_lighting_devices


SYMBOL = "Robe Pointe"


@pytest.fixture
def placement(root, fake_vs, monkeypatch):
    ast.parse(files("vwmcp").joinpath("lighting_insert.py").read_text(), feature_version=(3, 9))
    layers = {1: "Main", 2: "Fixtures", 3: "Sheet"}
    objects = {
        10: {"type": 16, "symbol": SYMBOL},
        11: {"type": 15, "symbol": SYMBOL, "layer": 1},
        12: {"type": 86, "symbol": SYMBOL, "layer": 2},
        13: {"type": 15, "symbol": SYMBOL, "layer": 2},
    }
    state = {"active": 1, "last": 11, "counter": 13, "partial": False,
             "skip_placement": False, "rewrite_channel": False,
             "document": "/projects/Show.vwx", "has_record": True}
    selected, deleted = {11, 12}, []

    def create(type_code, name, point):
        state["counter"] += 1
        handle = state["counter"]
        objects[handle] = {"type": type_code, "symbol": name, "location": point,
                           "layer": state["active"], "class": "None", "fields": {}}
        state["last"] = handle
        return handle

    def symbol(name, xy, rotation):
        if not state["skip_placement"]:
            create(15, name, (*xy, 0.0))

    def delete(handle):
        deleted.append(handle)
        del objects[handle]
        selected.discard(handle)

    def convert(command, index):
        assert command == "Convert to Instrument"
        placed = sorted(selected, reverse=True)
        # Reverse order models a different iteration order in the CAD command.
        for handle in placed[:1] if state["partial"] else placed:
            assert handle > 13 and objects[handle]["type"] == 15
            old = objects.pop(handle)
            selected.remove(handle)
            device = create(86, old["symbol"], old["location"])
            objects[device]["fields"].update({"Inst Type": SYMBOL, "Num Channels": "24", "Symbol Name": SYMBOL})
            selected.add(device)

    def layer_objects(layer):
        return [handle for handle, obj in objects.items() if obj.get("layer") == layer]

    def next_obj(handle):
        siblings = layer_objects(objects[handle]["layer"])
        return next(iter(siblings[siblings.index(handle) + 1:]), 0)

    def reset(handle):
        if state["rewrite_channel"]:
            objects[handle]["fields"]["Channel"] = "90"

    fake_vs.GetFPathName = lambda: state["document"]
    fake_vs.GetObject = lambda name: 10 if name.casefold() == SYMBOL.casefold() else 0
    fake_vs.GetTypeN = lambda handle: objects[handle]["type"]
    fake_vs.GetName = lambda handle: (
        {"light-record": "Light Info Record", "device-record": "Lighting Device"}[handle]
        if isinstance(handle, str) else objects[handle]["symbol"]
    )
    fake_vs.GetSymName = lambda handle: objects[handle]["symbol"]
    fake_vs.NumRecords = lambda handle: int(state["has_record"]) if handle == 10 else 0
    fake_vs.GetRecord = lambda handle, index: "light-record"
    fake_vs.GetParametricRecord = lambda handle: "device-record"
    fake_vs.GetLayer = lambda handle: objects[handle]["layer"]
    fake_vs.GetLName = layers.__getitem__
    fake_vs.GetLayerByName = lambda name: next((k for k, v in layers.items() if v == name), 0)
    fake_vs.GetObjectVariableInt = lambda handle, variable: 2 if handle == 3 else 1
    fake_vs.ActLayer = lambda: state["active"]
    fake_vs.Layer = lambda name: state.update(active=fake_vs.GetLayerByName(name))
    fake_vs.DSelectAll = selected.clear
    fake_vs.SetSelect = selected.add
    fake_vs.ForEachObject = lambda callback, criteria: [callback(i) for i in sorted(selected)]
    fake_vs.FInLayer = lambda layer: next(iter(layer_objects(layer)), 0)
    fake_vs.NextObj = next_obj
    fake_vs.GetObjectUuid = lambda handle: f"uuid-{handle}"
    fake_vs.GetObjectByUuid = lambda uuid: next((i for i in objects if uuid == f"uuid-{i}"), 0)
    fake_vs.Symbol = symbol
    fake_vs.LNewObj = lambda: state["last"]
    fake_vs.DoMenuTextByName = convert
    fake_vs.DelObject = delete
    fake_vs.GetSymLoc3D = lambda handle: objects[handle]["location"]
    fake_vs.Move3DObj = lambda handle, x, y, z: objects[handle].update(
        location=tuple(a + b for a, b in zip(objects[handle]["location"], (x, y, z)))
    )
    fake_vs.ResetObject = reset
    fake_vs.SetRField = lambda handle, record, field, value: objects[handle]["fields"].update({field: value})
    fake_vs.GetRField = lambda handle, record, field: objects[handle]["fields"].get(field, "")
    fake_vs.ClassNum = lambda: 1
    fake_vs.ClassList = lambda index: "Lighting-FX"
    fake_vs.GetClass = lambda handle: objects[handle]["class"]
    fake_vs.SetClass = lambda handle, name: objects[handle].update({"class": name})

    bridge = Bridge(root=root, trigger=lambda: vwmcp_bridge.run_pending(root, vs_module=fake_vs))
    bridge.bound_document = state["document"]
    state["bridge"] = bridge
    journal = Journal(root / "journal.jsonl")
    monkeypatch.setattr(app, "get_bridge", lambda: bridge)
    monkeypatch.setattr(app, "get_journal", lambda: journal)
    return objects, state, selected, deleted, journal


def test_native_fixture_batch_preserves_order_selection_layer_and_undo(placement):
    objects, state, selected, _, journal = placement
    result = vw_insert_lighting_devices(
        SYMBOL, [(0, 0), (1000, 2000)], layer="Fixtures", class_name="Lighting-FX",
        z=100, position="FOH", start_unit=2, channel=101,
    )
    assert result["layer"] == "Fixtures" and result["not_applied"] == []
    assert [(row["x"], row["y"], row["z"], row["Channel"], row["Unit Number"])
            for row in result["devices"]] == [(0, 0, 100, "101", "2"), (1000, 2000, 100, "102", "3")]
    assert all(row["class"] == "Lighting-FX" and row["Inst Type"] == SYMBOL
               and row["Num Channels"] == "24" for row in result["devices"])
    assert journal.peek(state["document"])["tool"] == "vw_insert_lighting_devices"
    assert state["active"] == 1 and selected == {11, 12}
    assert vw_revert_last()["deleted"] == 2
    assert set(objects) == {10, 11, 12, 13}


def test_partial_conversion_cleans_up_new_devices_and_unconverted_symbols(placement):
    objects, state, selected, deleted, journal = placement
    state["partial"] = True
    with pytest.raises(ToolError, match="converted 1 of 2"):
        vw_insert_lighting_devices(SYMBOL, [(0, 0), (1000, 2000)], layer="Fixtures")
    assert set(objects) == {10, 11, 12, 13} and set(deleted) == {14, 16}
    assert state["active"] == 1 and selected == {11, 12} and not journal.path.exists()


def test_invalid_class_or_symbol_record_and_stale_handle_leave_existing_objects(placement):
    objects, state, selected, deleted, _ = placement
    with pytest.raises(ToolError, match="No class named"):
        vw_insert_lighting_devices(SYMBOL, [(0, 0)], class_name="Missing")
    state["has_record"] = False
    with pytest.raises(ToolError, match="Light Info Record"):
        vw_insert_lighting_devices(SYMBOL, [(0, 0)])
    state.update(has_record=True, skip_placement=True)
    with pytest.raises(ToolError, match="did not create an instance"):
        vw_insert_lighting_devices(SYMBOL, [(0, 0)], layer="Fixtures")
    assert set(objects) == {10, 11, 12, 13} and not deleted
    assert state["active"] == 1 and selected == {11, 12}


def test_spotlight_field_overrides_are_reported_from_a_fresh_job(placement):
    _, state, _, _, _ = placement
    state["rewrite_channel"] = True
    result = vw_insert_lighting_devices(SYMBOL, [(0, 0)], channel=101)
    assert result["devices"][0]["Channel"] == "90"
    assert result["not_applied"][0]["fields"]["Channel"] == {"requested": "101", "actual": "90"}


def test_trigger_refusal_after_withdrawal_preserves_previous_undo(placement):
    _, state, _, _, journal = placement
    previous = [{"op": "created", "uuid": "uuid-11"}]
    journal.record(state["document"], "prior_tool", previous)

    def refuse_trigger():
        raise TriggerError("Vectorworks has no open drawing")

    state["bridge"].trigger = refuse_trigger
    with pytest.raises(ToolError, match="no open drawing"):
        vw_insert_lighting_devices(SYMBOL, [(0, 0)])
    assert journal.peek(state["document"])["ops"] == previous
