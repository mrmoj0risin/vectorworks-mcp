"""Server side of the job-folder bridge.

The server writes <root>/jobs/<id>.json, fires a trigger that makes
Vectorworks run the "MCP Run Job" menu command (which calls
vwmcp_bridge.run_pending), then waits for <root>/results/<id>.json.
"""

from __future__ import annotations

import itertools
import json
import os
import re
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from vwmcp.leases import ProjectLeases

DEFAULT_ROOT = Path(os.environ.get("VWMCP_HOME", Path.home() / ".vwmcp"))
DEFAULT_TIMEOUT = float(os.environ.get("VWMCP_TIMEOUT", "30"))


class BridgeError(RuntimeError):
    """The bridge could not deliver a job or its result."""


class BridgeTimeout(BridgeError):
    pass


class TriggerError(BridgeError):
    pass


class Bridge:
    def __init__(
        self,
        root: Path | str = DEFAULT_ROOT,
        trigger: Callable[[], None] | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        poll_interval: float = 0.05,
    ):
        self.bound_document = None
        self.root = Path(root)
        self.leases = ProjectLeases(self.root, uuid4().hex)
        self.jobs = self.root / "jobs"
        self.results = self.root / "results"
        self.receipts = self.root / "receipts"
        self.log_path = self.root / "vwmcp.log"
        if trigger is None:
            from vwmcp.trigger import default_trigger

            trigger = default_trigger(self.root)
        self.trigger = trigger
        self.timeout = timeout
        self.poll_interval = poll_interval
        self._lock = threading.Lock()  # one job in flight: one trigger, one undo step
        self._seq = itertools.count()

    def log(self, message: str) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().isoformat(timespec="seconds")
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(f"{stamp} {message}\n")

    def _new_job_id(self) -> str:
        # Zero-padded so the bridge's name sort is submission order.
        return f"{time.time_ns():020d}-{os.getpid()}-{next(self._seq):06d}"

    def run(self, code: str, timeout: float | None = None) -> dict:
        """Run code inside Vectorworks; return the bridge's result dict."""
        timeout = self.timeout if timeout is None else timeout
        with self._lock:
            return self._run_locked(code, timeout)

    def _run_locked(self, code: str, timeout: float) -> dict:
        started = time.monotonic()
        self.jobs.mkdir(parents=True, exist_ok=True)
        self.results.mkdir(parents=True, exist_ok=True)
        job_id = self._new_job_id()
        job_path = self.jobs / f"{job_id}.json"
        result_path = self.results / f"{job_id}.json"
        from vwmcp.operation import writing
        job = {"protocol_version": 2, "id": job_id, "code": code, "created": time.time(), "ttl": timeout}
        if writing.get():
            if not self.bound_document:
                raise BridgeError("document_not_bound")
            job["expected_document"] = self.bound_document
            job["allowed_root"] = os.environ.get("VWMCP_ALLOWED_PROJECT_ROOT")
        tmp = job_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(job), encoding="utf-8")
        os.replace(tmp, job_path)

        trigger_started = time.monotonic()
        try:
            self.trigger()
        except TriggerError as e:
            if self._withdraw(job_path):
                self._record(job_id, "not_run", started)
            self.log(f"trigger failed for job {job_id}: {e}")
            raise TriggerError(f"{e} (job {job_id})") from e

        trigger_seconds = time.monotonic() - trigger_started
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if result_path.exists():
                return self._consume(result_path, job_id, started, trigger_seconds)
            time.sleep(self.poll_interval)

        if self._withdraw(job_path):
            self._record(job_id, "not_run", started, trigger_seconds)
            msg = (
                f"Vectorworks did not pick up the job within {timeout:g}s. "
                "Check that a document is open, no dialog is showing, and the "
                "'MCP Run Job' menu command is in your workspace."
            )
        else:
            if result_path.exists():
                return self._consume(result_path, job_id, started, trigger_seconds)
            # Claimed but unfinished: still running inside Vectorworks.
            msg = (
                f"Job is still running in Vectorworks after {timeout:g}s; "
                f"its result will land in {result_path}."
            )
        self.log(f"timeout job {job_id}: {msg}")
        raise BridgeTimeout(f"{msg} Job ID: {job_id}. Check vw_job_status before retrying.")

    def _withdraw(self, job_path: Path) -> bool:
        """Remove a job Vectorworks has not claimed. True if it was unclaimed."""
        try:
            job_path.unlink()
            return True
        except FileNotFoundError:
            return False

    def _consume(self, result_path: Path, job_id: str, started: float, trigger_seconds: float) -> dict:
        res = json.loads(result_path.read_text(encoding="utf-8"))
        self._record(job_id, "finished", started, trigger_seconds, res)
        result_path.unlink()
        return res

    def _record(self, job_id: str, state: str, started: float,
                trigger_seconds: float | None = None, result: dict | None = None) -> None:
        receipt = {"id": job_id, "state": state, "total_seconds": round(time.monotonic() - started, 4)}
        if trigger_seconds is not None:
            receipt["trigger_seconds"] = round(trigger_seconds, 4)
        if result is not None:
            receipt.update(ok=result.get("ok"), vectorworks_seconds=result.get("duration"))
        # Diagnostics must not turn a completed edit into a reported failure.
        with suppress(OSError):
            self.receipts.mkdir(parents=True, exist_ok=True)
            path = self.receipts / f"{job_id}.json"
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(receipt), encoding="utf-8")
            os.replace(tmp, path)
            for old in sorted(self.receipts.glob("*.json"))[:-128]:
                old.unlink(missing_ok=True)

    def job_status(self, job_id: str | None = None) -> dict:
        """Inspect status without reading script source or sending a CAD job."""
        if job_id is None:
            latest = max(self.receipts.glob("*.json"), default=None)
            if latest is None:
                return {"id": None, "state": "unknown"}
            job_id = latest.stem
        if not re.fullmatch(r"[0-9]{20}-[0-9]+-[0-9]{6,}", job_id):
            raise BridgeError("invalid_job_id: use the ID from the MCP error or vw_doctor")
        # A consumed result is replaced by a receipt before it is deleted.
        for folder in (self.results, self.receipts):
            try:
                data = json.loads((folder / f"{job_id}.json").read_text(encoding="utf-8"))
            except FileNotFoundError:
                continue
            if folder == self.receipts:
                return data
            return {"id": job_id, "state": "finished", "ok": data.get("ok"),
                    "vectorworks_seconds": data.get("duration")}
        for folder, suffix, state in (
            (self.jobs, ".running", "claimed"),
            (self.jobs, ".json", "queued"),
            (self.root / "recovered", ".running", "outcome_unknown"),
        ):
            if (folder / f"{job_id}{suffix}").exists():
                return {"id": job_id, "state": state}
        return {"id": job_id, "state": "unknown"}
