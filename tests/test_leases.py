from types import SimpleNamespace

import pytest
import vwmcp_bridge
from mcp.server.mcpserver.exceptions import ToolError

from vwmcp import app, leases
from vwmcp.client import Bridge
from vwmcp.journal import Journal
from vwmcp.tools import generic


@pytest.fixture
def shared_session(root, fake_vs, monkeypatch):
    session = SimpleNamespace(
        project_a=str(root / "a" / "Plot.vwx"),
        project_b=str(root / "b" / "Plot.vwx"),
    )
    session.active_document = session.project_a
    fake_vs.GetFPathName = lambda: session.active_document

    def run_job():
        return vwmcp_bridge.run_pending(root, vs_module=fake_vs)

    session.first = Bridge(root=root, trigger=run_job)
    session.second = Bridge(root=root, trigger=run_job)
    session.first.bound_document = session.project_a
    session.second.bound_document = session.project_a
    session.client = session.first
    session.calls = fake_vs.calls
    monkeypatch.setattr(app, "get_bridge", lambda: session.client)
    monkeypatch.setattr(app, "get_journal", lambda: Journal(root / "journal.jsonl"))
    monkeypatch.delenv("VWMCP_ALLOWED_PROJECT_ROOT", raising=False)
    return session


def test_lease_reserves_writes_across_clients_and_allows_reads(shared_session):
    session = shared_session
    generic.vw_acquire_write_lease()
    assert generic.vw_write_lease_status()["holder"] == "this_session"
    assert generic.vw_exec_python("vs.calls.append('first')")["ok"]

    session.client = session.second
    assert generic.vw_write_lease_status()["holder"] == "another_session"
    assert generic.vw_exec_python("vs.GetFName()", modifies_document=False)["value"] == "Plot.vwx"

    with pytest.raises(ToolError, match="project_write_reserved"):
        generic.vw_exec_python("vs.calls.append('blocked')")
    with pytest.raises(ToolError, match="project_write_reserved"):
        generic.vw_insert_symbol("blocked", 0, 0)
    with pytest.raises(ToolError, match="project_write_reserved"):
        generic.vw_release_write_lease()
    with pytest.raises(ToolError, match="project_write_reserved"):
        generic.vw_acquire_write_lease()
    assert session.calls == ["first"]

    session.client = session.first
    generic.vw_release_write_lease()
    session.client = session.second
    assert generic.vw_exec_python("vs.calls.append('second')")["ok"]
    assert session.calls == ["first", "second"]


def test_independent_project_leases_still_respect_active_document_guard(shared_session):
    session = shared_session
    generic.vw_acquire_write_lease()
    session.client = session.second
    session.second.bound_document = session.project_b
    session.active_document = session.project_b
    generic.vw_acquire_write_lease()
    assert generic.vw_exec_python("vs.calls.append('project B')")["ok"]
    assert generic.vw_write_lease_status(path=session.project_a)["holder"] == "another_session"

    session.client = session.first
    with pytest.raises(ToolError, match="wrong_document"):
        generic.vw_exec_python("vs.calls.append('wrong active document')")
    assert session.calls == ["project B"]

    # Explicit release works after switching away from the previous project.
    session.first.bound_document = session.project_b
    generic.vw_release_write_lease(path=session.project_a)
    assert generic.vw_write_lease_status(path=session.project_a)["holder"] is None
    assert generic.vw_write_lease_status()["holder"] == "another_session"


def test_lease_renewal_extends_expiration_and_allows_takeover_after_expiry(
    shared_session, monkeypatch
):
    session = shared_session
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(leases, "time", SimpleNamespace(time=lambda: clock.now))
    generic.vw_acquire_write_lease(duration_seconds=30)
    clock.now += 20
    generic.vw_acquire_write_lease(duration_seconds=30)

    session.client = session.second
    clock.now += 29
    with pytest.raises(ToolError, match="project_write_reserved"):
        generic.vw_acquire_write_lease()

    clock.now += 1
    generic.vw_acquire_write_lease()
    assert generic.vw_write_lease_status()["holder"] == "this_session"
    session.client = session.first
    assert generic.vw_write_lease_status()["holder"] == "another_session"

    session.client = session.second
    assert generic.vw_exec_python("vs.calls.append('new owner')")["ok"]
    generic.vw_release_write_lease()

    session.client = session.first
    with pytest.raises(ToolError, match="project_write_lease_expired"):
        generic.vw_exec_python("vs.calls.append('stale plan')")
    assert session.calls == ["new owner"]
    generic.vw_acquire_write_lease()
    assert generic.vw_exec_python("vs.calls.append('new plan')")["ok"]
