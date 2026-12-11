import os
import time

import pytest

from vwmcp import mac_alert
from vwmcp.client import TriggerError
from vwmcp.trigger import MacTrigger, parse_etime


class FakeProc:
    def __init__(self, done=True):
        self.done = done

    def poll(self):
        return 0 if self.done else None


def make(root, uptime, procs=None, script_error_alert=lambda: False):
    procs = [] if procs is None else procs

    def spawn(args):
        procs.append(args)
        return FakeProc(done=False)

    t = MacTrigger(root, app="Vectorworks 2026", uptime=lambda: uptime, spawn=spawn,
                   busy_grace=0.05, poll_interval=0.001, script_error_alert=script_error_alert)
    return t, procs


def test_refuses_when_vectorworks_not_running(root):
    t, procs = make(root, uptime=None)
    with pytest.raises(TriggerError, match="not running"):
        t()
    assert procs == []


def test_refuses_while_vectorworks_is_still_starting(root):
    # Scripts sent during launch crash Vectorworks 2026.
    t, procs = make(root, uptime=5)
    with pytest.raises(TriggerError, match="starting"):
        t()
    assert procs == []


def test_sends_menu_command_via_vectorscript_file(root):
    t, procs = make(root, uptime=600)
    t()
    (args,) = procs
    assert args[0] == "osascript"
    joined = " ".join(args)
    assert 'tell application "Vectorworks 2026" to run VectorScript' in joined
    vss = (root / "trigger.vss").read_text()
    assert "DoMenuTextByName('MCP Run Job', 0)" in vss


def test_will_not_stack_events_while_previous_is_stuck(root):
    t, procs = make(root, uptime=600)
    t()
    with pytest.raises(TriggerError, match="dialog"):
        t()
    assert len(procs) == 1


def test_refuses_only_confirmed_script_errors_and_reports_the_latest_error(root, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    error_output = tmp_path / "Library/Application Support/Vectorworks/2026/Error Output"
    error_output.parent.mkdir(parents=True)
    error_output.write_text("Error: old\nError: Invalid parameter\nTraceback (most recent call last):\n")
    trigger, procs = make(root, uptime=600, script_error_alert=lambda: True)

    with pytest.raises(TriggerError, match="Script Errors alert.*Invalid parameter") as error:
        trigger()
    assert "Traceback" not in str(error.value)
    assert "old" not in str(error.value)
    assert procs == []

    os.utime(error_output, times=(time.time() - 1800, time.time() - 1800))
    with pytest.raises(TriggerError, match="Script Errors alert") as error:
        trigger()
    assert "Invalid parameter" not in str(error.value)


@pytest.mark.parametrize("layer", [0, 8])
def test_alert_metadata_requires_confirmation_for_generic_title(layer):
    window = {"kCGWindowOwnerName": "Vectorworks", "kCGWindowOwnerPID": 230,
              "kCGWindowName": "Vectorworks", "kCGWindowBounds": {"Width": 324, "Height": 130},
              "kCGWindowLayer": layer}

    assert not mac_alert._matches_alert([window], "Vectorworks 2026", lambda: 230, lambda pid: False)
    assert not mac_alert._matches_alert([window], "Vectorworks 2026", lambda: 231, lambda pid: True)
    assert mac_alert._matches_alert([window], "Vectorworks 2026", lambda: 230, lambda pid: pid == 230)

    window["kCGWindowName"] = "Script Errors"
    assert mac_alert._matches_alert([window], "Vectorworks 2026", lambda: 230, lambda pid: False)
    window.pop("kCGWindowName")  # Window titles can be unavailable without Screen Recording access.
    assert not mac_alert._matches_alert([window], "Vectorworks 2026", lambda: 230, lambda pid: True)


def test_unavailable_macos_diagnostics_do_not_prevent_dispatch(root, monkeypatch):
    def unavailable():
        raise OSError("CoreGraphics unavailable")

    monkeypatch.setattr(mac_alert.sys, "platform", "darwin")
    monkeypatch.setattr(mac_alert, "_mac_windows", unavailable)
    trigger, procs = make(root, uptime=600, script_error_alert=None)
    trigger()
    assert len(procs) == 1


@pytest.mark.parametrize(
    "text,secs", [("00:07", 7), ("12:34", 754), ("01:00:00", 3600), ("2-00:00:01", 172801)]
)
def test_parse_etime(text, secs):
    assert parse_etime(text) == secs


class SlowProc:
    """Finishes after a few polls, like osascript returning just after the result lands."""

    def __init__(self, polls_until_done=3):
        self.left = polls_until_done

    def poll(self):
        self.left -= 1
        return 0 if self.left <= 0 else None


def test_waits_briefly_for_previous_event_to_finish(root):
    procs = []
    t = MacTrigger(root, uptime=lambda: 600, spawn=lambda a: procs.append(a) or SlowProc(),
                   busy_grace=1.0, poll_interval=0.001)
    t()
    t()  # previous proc finishes within the grace period
    assert len(procs) == 2
