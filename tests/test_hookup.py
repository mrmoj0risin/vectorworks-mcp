import json
from types import SimpleNamespace

import pytest
import vwmcp_bridge
from mcp.server.mcpserver.exceptions import ToolError

from vwmcp import app
from vwmcp.client import Bridge
from vwmcp.journal import Journal, JournalError
from vwmcp.tools import generic, hookup


@pytest.fixture
def plot(root, fake_vs, monkeypatch):
    doc = str(root / "Show.vwx")
    fixtures = {
        1: {"uuid": "u1", "Channel": "101", "Position": "FOH", "Unit Number": "1",
            "Color": "blue", "Purpose": "Wash", "UniverseAddress": "1/1"},
        2: {"uuid": "u2", "Channel": "102", "Position": "Сцена", "Unit Number": "1",
            "Color": "blue", "Purpose": "Special", "UniverseAddress": "1/17"},
    }
    fields = [field for field in fixtures[1] if field != "uuid"] + ["Universe", "DMX Address", "Absolute Address"]
    jobs = []
    journal = Journal(root / "journal.jsonl")

    fake_vs.GetFPathName = lambda: doc
    fake_vs.ForEachObject = lambda callback, criteria: [callback(handle) for handle in fixtures]
    fake_vs.GetParametricRecord = lambda handle: handle + 10
    fake_vs.NumFields = lambda _record: len(fields)
    fake_vs.GetFldName = lambda _record, index: fields[index - 1]
    fake_vs.GetObjectUuid = lambda handle: fixtures[handle]["uuid"]
    fake_vs.GetObjectByUuid = lambda uuid: next(handle for handle, row in fixtures.items() if row["uuid"] == uuid)
    fake_vs.GetLName = lambda _layer: "Lights"
    fake_vs.GetLayer = lambda _handle: 100
    fake_vs.GetClass = lambda _handle: "Lighting"
    fake_vs.GetTypeN = lambda _handle: 86
    fake_vs.GetRField = lambda handle, _record, field: fixtures[handle].get(field, "")

    def set_field(handle, _record, field, value):
        fixtures[handle][field] = value

    def reset(handle):
        if fixtures[handle]["Color"] == "rejected":
            fixtures[handle]["Color"] = "blue"

    fake_vs.SetRField = set_field
    fake_vs.ResetObject = reset

    def run_job():
        (pending,) = (root / "jobs").glob("*.json")
        jobs.append(json.loads(pending.read_text()))
        vwmcp_bridge.run_pending(root, vs_module=fake_vs)

    bridge = Bridge(root=root, trigger=run_job)
    monkeypatch.setattr(app, "get_bridge", lambda: bridge)
    monkeypatch.setattr(app, "get_journal", lambda: journal)
    monkeypatch.delenv("VWMCP_ALLOWED_PROJECT_ROOT", raising=False)
    return SimpleNamespace(doc=doc, bridge=bridge, fixtures=fixtures, jobs=jobs, journal=journal)


def test_preview_matches_live_fixture_and_leaves_blank_fields_untouched(plot, tmp_path):
    source = tmp_path / "patch.tsv"
    source.write_text("Pos\tUnit\tGel\tНазначение\tNotes\nСцена\t1\tR22\t\tignored\n", encoding="utf-8-sig")

    out = hookup.vw_import_hookup(str(source), key="position+unit_number", column_map={"Назначение": "Purpose"})

    assert out == {
        "dry_run": True, "document": plot.doc, "rows": 1, "skipped_rows": 0,
        "ignored_columns": ["Notes"], "updates": [{
            "uuid": "u2", "line": 2, "key": {"Position": "Сцена", "Unit Number": "1"},
            "fields": {"Color": "R22"},
        }],
    }
    assert plot.fixtures[2]["Color"] == "blue"
    with pytest.raises(JournalError, match="nothing to revert"):
        plot.journal.peek(plot.doc)
    assert len(plot.jobs) == 1 and "expected_document" not in plot.jobs[0]


def test_apply_checks_bound_path_verifies_and_journals_one_revertible_edit(plot, tmp_path):
    source = tmp_path / "patch.csv"
    source.write_text('Ch;Address;Gel;Purpose\n101;21/101;rejected;"Front; warm"\n102;;R22;\n', encoding="utf-8")
    plot.bridge.bound_document = plot.doc

    out = hookup.vw_import_hookup(str(source), dry_run=False)

    assert out["dry_run"] is False
    assert out["result"][0]["after"] == {"UniverseAddress": "21/101", "Purpose": "Front; warm", "Color": "blue"}
    assert out["result"][0]["not_applied"] == {"Color": {"requested": "rejected", "actual": "blue"}}
    assert out["result"][1]["after"] == {"Color": "R22"}
    assert len(plot.jobs) == 3 and all(job["expected_document"] == plot.doc for job in plot.jobs)
    assert plot.journal.peek(plot.doc)["tool"] == "vw_set_lighting_device_fields"
    generic.vw_revert_last()
    assert plot.fixtures[1]["UniverseAddress"] == "1/1"
    assert plot.fixtures[1]["Purpose"] == "Wash"
    assert plot.fixtures[2]["Color"] == "blue"


@pytest.mark.parametrize(("csv_data", "message"), [
    ("Channel,Gel\n101,red\n101,blue\n", "Lines 2 and 3 both edit"),
    ("Unit,Gel\n1,red\n", "matches 2 Lighting Devices"),
    ("Channel,Gel\n999,red\n", "matches 0 Lighting Devices"),
    ("Channel,Gel\n,red\n", "missing a fixture key"),
    ("Channel,Gel,Color\n101,red,blue\n", "Multiple hookup columns"),
    ("Channel,Address,Universe\n101,2/1,3\n", "conflicting DMX address columns"),
    ("Channel,Address\n101,2-1\n", "invalid DMX address"),
    ("Channel,DMX Address\n101,513\n", "invalid DMX address"),
    ("Channel,Universe\n101,0\n", "invalid DMX address"),
    ("Channel,Absolute Address\n101,-5\n", "invalid Absolute Address"),
    ("Channel,Gel\n101,red,extra\n", "more cells than the header"),
])
def test_apply_rejects_invalid_plan_before_writing(plot, tmp_path, csv_data, message):
    source = tmp_path / "patch.csv"
    source.write_text(csv_data, encoding="utf-8")
    plot.bridge.bound_document = plot.doc
    key = "unit_number" if csv_data.startswith("Unit,") else "channel"

    with pytest.raises(ToolError, match=message):
        hookup.vw_import_hookup(str(source), key=key, dry_run=False)

    assert len(plot.jobs) <= 1
    assert plot.fixtures[1]["Color"] == "blue"
    with pytest.raises(JournalError, match="nothing to revert"):
        plot.journal.peek(plot.doc)


def test_apply_requires_bound_document_and_respects_other_session_lease(plot, tmp_path):
    source = tmp_path / "patch.csv"
    source.write_text("Channel,Gel\n101,red\n", encoding="utf-8")

    with pytest.raises(ToolError, match="document_not_bound"):
        hookup.vw_import_hookup(str(source), dry_run=False)

    plot.bridge.bound_document = plot.doc
    another = Bridge(root=plot.bridge.root, trigger=lambda: None)
    another.leases.acquire(plot.doc, duration_seconds=300)

    with pytest.raises(ToolError, match="project_write_reserved"):
        hookup.vw_import_hookup(str(source), dry_run=False)

    assert not plot.jobs


def test_split_and_absolute_addresses_are_written_and_reverted_as_universe_address(plot, tmp_path):
    source = tmp_path / "patch.csv"
    source.write_text("Channel,Universe,DMX Address,Absolute Address\n101,21,,\n102,,,529\n", encoding="utf-8")
    plot.bridge.bound_document = plot.doc

    out = hookup.vw_import_hookup(str(source), dry_run=False)

    assert [row["after"] for row in out["result"]] == [{"UniverseAddress": "21/1"}, {"UniverseAddress": "2/17"}]
    generic.vw_revert_last()
    assert plot.fixtures[1]["UniverseAddress"] == "1/1"
    assert plot.fixtures[2]["UniverseAddress"] == "1/17"


def test_apply_refuses_another_document_with_the_same_name(plot, tmp_path):
    source = tmp_path / "patch.csv"
    source.write_text("Channel,Gel\n101,red\n", encoding="utf-8")
    plot.bridge.bound_document = str(plot.bridge.root / "other" / "Show.vwx")

    with pytest.raises(ToolError, match="wrong_document"):
        hookup.vw_import_hookup(str(source), dry_run=False)

    assert plot.fixtures[1]["Color"] == "blue"
