import ast
import threading

import pytest
import vwmcp_bridge

from vwmcp import calls
from vwmcp.client import Bridge


class Runner:
    def __init__(self, root, vs):
        self.root, self.vs = root, vs

    def __call__(self):
        threading.Thread(
            target=vwmcp_bridge.run_pending, args=(self.root,), kwargs={"vs_module": self.vs}
        ).start()


@pytest.fixture
def bridge(root, fake_vs):
    return Bridge(root=root, trigger=Runner(root, fake_vs), poll_interval=0.01, timeout=2)


def test_vwlib_is_python39_compatible():
    # Vectorworks 2026 embeds Python 3.9; the prelude must parse there.
    ast.parse(calls.VWLIB_SOURCE, feature_version=(3, 9))


def test_call_runs_a_vwlib_function_with_json_args(bridge):
    assert calls.call(bridge, "_str", x=None) == ""


def test_call_passes_awkward_strings_safely(bridge):
    tricky = "O'Brien's \"FOH\" truss\n\\ end"
    assert calls.call(bridge, "_str", x=tricky) == tricky


def test_vw_side_exception_becomes_vwerror_with_traceback(bridge):
    with pytest.raises(calls.VWError) as e:
        calls.call(bridge, "handle", uuid="nope")
    assert "GetObjectByUuid" in e.value.traceback or "AttributeError" in str(e.value)


@pytest.fixture
def find_objects_fixture(fake_vs):
    objects = {
        "near-match": ("станки", "2_Сцена", 3),
        "first": ("Станки", "2_Сцена", 3),
        "second": ("Станки", "2_Сцена", 3),
        "awkward": ("O'Brien *", "2_Сцена", 3),
        "unsupported": ("O'Brien *", "Old layout", 29),
    }

    def candidates(callback, criteria):
        fake_vs.calls.append(criteria)
        if criteria == "((C='Станки') & (L='2_Сцена') & (T=RECT))":
            # A native filter may include a case-insensitive match.
            handles = ("near-match", "first", "second")
        elif criteria == "((L='2_Сцена'))":
            handles = ("near-match", "first", "second", "awkward")
        elif criteria == "(ALL)":
            handles = objects
        else:
            raise AssertionError("Unexpected criteria: " + criteria)
        for handle in handles:
            callback(handle)

    fake_vs.ForEachObject = candidates
    fake_vs.GetClass = lambda handle: objects[handle][0]
    fake_vs.GetLayer = lambda handle: objects[handle][1]
    fake_vs.GetLName = lambda layer: layer
    fake_vs.GetTypeN = lambda handle: objects[handle][2]
    fake_vs.GetObjectUuid = lambda handle: handle
    fake_vs.GetName = lambda handle: handle
    fake_vs.GetBBox = lambda handle: ((0, 0), (1, 1))
    fake_vs.NumRecords = lambda handle: 0
    return fake_vs


def test_find_objects_combines_native_filters_and_rechecks_before_limit(bridge, find_objects_fixture):
    result = calls.call(bridge, "find_objects", cls="Станки", layer="2_Сцена", type_="Rectangle", limit=1)
    assert [obj["uuid"] for obj in result] == ["first"]
    assert find_objects_fixture.calls == ["((C='Станки') & (L='2_Сцена') & (T=RECT))"]


def test_find_objects_falls_back_when_class_requires_escaping(bridge, find_objects_fixture):
    partial = calls.call(bridge, "find_objects", cls="O'Brien *", layer="2_Сцена")
    fallback = calls.call(bridge, "find_objects", cls="O'Brien *", type_=29)
    assert [obj["uuid"] for obj in partial] == ["awkward"]
    assert [obj["uuid"] for obj in fallback] == ["unsupported"]
    assert find_objects_fixture.calls == ["((L='2_Сцена'))", "(ALL)"]
