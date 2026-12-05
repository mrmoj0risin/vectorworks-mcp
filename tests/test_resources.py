import pytest
import vwmcp_bridge
from mcp.server.mcpserver.exceptions import ToolError

from vwmcp import app, library
from vwmcp.client import Bridge
from vwmcp.journal import Journal
from vwmcp.tools import resources


def test_import_resolves_exact_name_and_skips_conflicts(root, fake_vs, monkeypatch):
    catalog = root / "Libraries"
    catalog.mkdir(parents=True)
    source = catalog / "Approved.vwx"
    source.touch()
    document = str(root / "Drawing.vwx")
    fake_vs.GetFPathName = lambda: document
    fake_vs.BuildResourceListN = lambda kind, path: (7, 2)
    fake_vs.GetActualNameFromResourceList = lambda _, i: ("RB Point Variant", "RB Point")[i-1]
    fake_vs.GetName = lambda handle: "RB Point"
    fake_vs.GetTypeN = lambda handle: 16
    fake_vs.GetObject = lambda name: 0
    calls = []

    def import_resource(list_id, index, conflict):
        calls.append((list_id, index, conflict("dependency")))
        return 1

    fake_vs.ImportResToCurFileN = import_resource
    bridge = Bridge(root=root, trigger=lambda: vwmcp_bridge.run_pending(root, vs_module=fake_vs))
    bridge.bound_document = document
    monkeypatch.setattr(app, "get_bridge", lambda: bridge)
    monkeypatch.setattr(app, "get_journal", lambda: Journal(root / "journal.jsonl"))
    monkeypatch.delenv("VWMCP_ALLOWED_PROJECT_ROOT", raising=False)
    monkeypatch.setattr(library, "library_roots", lambda: [library.LibraryRoot("vectorworks", catalog)])
    found = resources.vw_list_library("approved")
    assert found["files"][0]["path"] == str(source)
    assert resources.vw_list_library(path=str(source), name_contains="variant")["names"] == ["RB Point Variant"]
    assert resources.vw_import_resource(str(source), "RB Point")["name"] == "RB Point"
    assert calls == [(7, 2, 0)]
    assert Journal(root / "journal.jsonl").peek(document)["ops"] is None

    fake_vs.GetObject = lambda name: 1
    with pytest.raises(ToolError, match="already exists"):
        resources.vw_import_resource(str(source), "RB Point")
    assert calls == [(7, 2, 0)]
