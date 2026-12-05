import json
import os
from pathlib import Path

import pytest
import vwmcp_bridge
from mcp.server.mcpserver.exceptions import ToolError

from vwmcp import app, library
from vwmcp.client import Bridge
from vwmcp.journal import Journal
from vwmcp.tools.cloud_resources import vw_import_cloud_symbol, vw_search_resource_manager


@pytest.fixture
def catalog(root, fake_vs, monkeypatch):
    library_dir = root / "Libraries"
    library_dir.mkdir(parents=True)
    downloaded = library_dir / "Robe.vwx"
    document = str(root / "Drawing.vwx")
    fake_vs.GetFPathName = lambda: document
    recorded = []

    def command(title, index):
        assert (title, index) == ("MCP Resource Manager", 0)
        request_path = Path(os.environ["VWMCP_RESOURCE_REQUEST"])
        assert request_path.parent.parent == root
        assert request_path.stat().st_mode & 0o077 == 0
        assert request_path.parent.stat().st_mode & 0o077 == 0
        request = json.loads(request_path.read_text(encoding="utf-8"))
        recorded.append(request)
        candidate = {"name": "Robe Pointe", "type_code": 16, "file_path": "Lighting/Robe.vwx"}
        response = {"protocol": 1, "ok": True}
        if request["operation"] == "search":
            response.update(candidates=[candidate], truncated=False)
        else:
            assert request["file_path"] == candidate["file_path"]
            downloaded.touch()
            response.update(name=candidate["name"], type_code=16, path=str(downloaded), was_online=True)
        request_path.with_name("response.json").write_text(json.dumps(response), encoding="utf-8")

    fake_vs.DoMenuTextByName = command
    fake_vs.BuildResourceListN = lambda type_code, path: (7, 1)
    fake_vs.GetActualNameFromResourceList = lambda list_id, index: "Robe Pointe"
    fake_vs.GetObject = lambda name: 0
    fake_vs.ImportResToCurFileN = lambda list_id, index, callback: "symbol"
    fake_vs.GetName = lambda handle: "Robe Pointe"
    fake_vs.GetTypeN = lambda handle: 16
    bridge = Bridge(root=root, trigger=lambda: vwmcp_bridge.run_pending(root, vs_module=fake_vs))
    bridge.bound_document = document
    journal = Journal(root / "journal.jsonl")
    monkeypatch.delenv("VWMCP_ALLOWED_PROJECT_ROOT", raising=False)
    monkeypatch.delenv("VWMCP_RESOURCE_REQUEST", raising=False)
    monkeypatch.setattr(app, "get_bridge", lambda: bridge)
    monkeypatch.setattr(app, "get_journal", lambda: journal)
    monkeypatch.setattr(library, "library_roots", lambda: [library.LibraryRoot("vectorworks", library_dir)])
    return bridge, recorded, journal


def test_native_catalog_and_guarded_import_use_exact_resource_and_private_job(catalog):
    bridge, recorded, journal = catalog
    search = vw_search_resource_manager("Robe Pointe")
    selected = search["candidates"][0]
    imported = vw_import_cloud_symbol(selected["name"], selected["file_path"], require_download=True)
    assert imported["name"] == "Robe Pointe" and imported["downloaded_from_cloud"]
    assert [row["operation"] for row in recorded] == ["search", "download"]
    assert journal.peek(bridge.bound_document)["ops"] is None
    assert "VWMCP_RESOURCE_REQUEST" not in os.environ
    assert not list(bridge.root.glob("rm-*"))


def test_unbound_import_stops_before_native_download(catalog):
    bridge, recorded, _ = catalog
    bridge.bound_document = None
    with pytest.raises(ToolError, match="document_not_bound"):
        vw_import_cloud_symbol("Robe Pointe", "Lighting/Robe.vwx")
    assert not recorded


def test_catalog_import_and_place_four_original_instances(catalog, fake_vs):
    bridge, _, journal = catalog
    instances = {}
    definition = "symbol"
    imported = False
    fake_vs.GetObject = lambda name: definition if imported else 0

    def import_definition(*args):
        nonlocal imported
        imported = True
        return definition

    fake_vs.ImportResToCurFileN = import_definition
    fake_vs.ActLayer = lambda: "Lighting"
    fake_vs.GetLName = lambda layer: layer
    fake_vs.GetLayerByName = lambda layer: layer
    fake_vs.GetLayer = lambda handle: "Lighting"
    fake_vs.GetObjectVariableInt = lambda handle, variable: 1
    fake_vs.GetTypeN = lambda handle: 16 if handle == definition else 15
    fake_vs.GetSymName = lambda handle: "Robe Pointe"
    fake_vs.GetSymLoc = lambda handle: instances[handle]
    fake_vs.GetObjectUuid = lambda handle: str(handle)
    fake_vs.LNewObj = lambda: next(reversed(instances), 0)
    fake_vs.Symbol = lambda name, point, rotation: instances.update({f"instance-{len(instances)+1}": point})
    fake_vs.DelObject = instances.pop

    search = vw_search_resource_manager("Robe Pointe")["candidates"][0]
    points = [(0.0, 0.0), (1000.0, 0.0), (0.0, 1000.0), (1000.0, 1000.0)]
    result = vw_import_cloud_symbol(
        search["name"], search["file_path"], positions=points, layer="Lighting", require_download=True
    )
    assert result["downloaded_from_cloud"] and result["layer"] == "Lighting"
    assert [(item["x"], item["y"]) for item in result["instances"]] == points
    expected = [f"instance-{i}" for i in range(1, 5)]
    assert [item["uuid"] for item in result["instances"]] == expected
    assert [op["uuid"] for op in journal.pop(bridge.bound_document)["ops"]] == expected
    assert journal.peek(bridge.bound_document)["ops"] is None
