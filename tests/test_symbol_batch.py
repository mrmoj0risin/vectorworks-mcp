import ast
from importlib.resources import files

import pytest
import vwmcp_bridge

from vwmcp import calls
from vwmcp.client import Bridge


@pytest.fixture
def placement(root, fake_vs):
    source = files("vwmcp").joinpath("symbol_batch.py").read_text()
    ast.parse(source, feature_version=(3, 9))
    layers = {"Main": 1, "Fixtures": 2, "Sheet": 3}
    objects = {10: (16, "Robe Pointe", None, None), 11: (15, "Robe Pointe", 1, (5, 6))}
    state = {"active": 1, "last": 11, "attempts": 0, "fail_on": None}
    deleted = []

    def symbol(name, point, rotation):
        assert rotation == 0
        state["attempts"] += 1
        if state["attempts"] == state["fail_on"]:
            return  # Vectorworks left the last-new handle unchanged.
        handle = 11 + state["attempts"]
        objects[handle] = (15, name, state["active"], point)
        state["last"] = handle

    def delete(handle):
        deleted.append(handle)
        del objects[handle]

    fake_vs.GetObject = lambda name: 10 if name == "Robe Pointe" else 0
    fake_vs.GetTypeN = lambda handle: objects[handle][0]
    fake_vs.GetName = fake_vs.GetSymName = lambda handle: objects[handle][1]
    fake_vs.GetLayer = lambda handle: objects[handle][2]
    fake_vs.GetSymLoc = lambda handle: objects[handle][3]
    fake_vs.GetLayerByName = lambda name: layers.get(name, 0)
    fake_vs.GetLName = lambda handle: next(name for name, layer in layers.items() if layer == handle)
    fake_vs.GetObjectVariableInt = lambda handle, variable: 2 if handle == 3 else 1
    fake_vs.ActLayer = lambda: state["active"]
    fake_vs.Layer = lambda name: state.update(active=layers[name])
    fake_vs.Symbol = symbol
    fake_vs.LNewObj = lambda: state["last"]
    fake_vs.GetObjectUuid = lambda handle: "uuid-%d" % handle
    fake_vs.DelObject = delete

    bridge = Bridge(root=root, trigger=lambda: vwmcp_bridge.run_pending(root, vs_module=fake_vs))

    def run(positions, layer="Fixtures"):
        return calls.call_with_source(bridge, source, "place_exact_symbol",
                                      name="Robe Pointe", positions=positions, layer=layer)

    return run, objects, state, deleted


def test_places_four_exact_instances_and_restores_layer(placement):
    run, objects, state, deleted = placement
    points = [[0, 0], [1000, 0], [0, 1000], [1000, 1000]]
    result = run(points)
    assert result["name"] == "Robe Pointe" and result["layer"] == "Fixtures"
    assert [(row["x"], row["y"]) for row in result["instances"]] == [tuple(point) for point in points]
    assert len({row["uuid"] for row in result["instances"]}) == 4
    assert objects[11][3] == (5, 6) and state["active"] == 1 and not deleted


def test_stale_last_handle_rolls_back_only_new_instances(placement):
    run, objects, state, deleted = placement
    state["fail_on"] = 3
    with pytest.raises(calls.VWError, match="did not create the exact symbol"):
        run([[0, 0], [1000, 0], [0, 1000], [1000, 1000]])
    assert set(objects) == {10, 11} and state["active"] == 1
    assert deleted == [13, 12]


def test_points_and_layer_are_checked_before_any_insertion(placement):
    run, _, state, _ = placement
    with pytest.raises(calls.VWError, match="distinct"):
        run([[0, 0], [0, 0]])
    with pytest.raises(calls.VWError, match="requires a design layer"):
        run([[0, 0]], layer="Sheet")
    assert state["attempts"] == 0 and state["active"] == 1
