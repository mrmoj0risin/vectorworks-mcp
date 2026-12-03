"""Expiring project write reservations shared by MCP server processes.

Read and update the lease file under the bridge's interprocess operation lock.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path


class ProjectLeases:
    def __init__(self, root: Path, client_id: str):
        self.path = root / "write-leases.json"
        self.client_id = client_id
        self._reserved_documents: set[str] = set()

    def _active(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        now = time.time()
        return {project: lease for project, lease in data.items() if lease["expires_at"] > now}

    def _save(self, leases: dict) -> None:
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(leases), encoding="utf-8")
        os.replace(temporary, self.path)

    def _check_owner(self, lease: dict | None) -> None:
        if lease and lease["owner"] != self.client_id:
            remaining = max(1, int(lease["expires_at"] - time.time() + 1))
            raise RuntimeError(
                f"project_write_reserved: another MCP session holds this project "
                f"for up to {remaining}s. Reads are still available."
            )

    def check_write(self, document: str) -> None:
        lease = self._active().get(document)
        self._check_owner(lease)
        if lease is None and document in self._reserved_documents:
            raise RuntimeError(
                "project_write_lease_expired: acquire a new lease and "
                "re-read the affected objects before writing"
            )

    def acquire(self, document: str, duration_seconds: int) -> dict:
        if not 30 <= duration_seconds <= 3600:
            raise RuntimeError("invalid_lease_duration: specify 30 to 3600 seconds")
        leases = self._active()
        self._check_owner(leases.get(document))
        expires_at = time.time() + duration_seconds
        leases[document] = {"owner": self.client_id, "expires_at": expires_at}
        self._save(leases)
        self._reserved_documents.add(document)
        return {"document": document, "holder": "this_session", "expires_at": expires_at}

    def release(self, document: str) -> bool:
        leases = self._active()
        lease = leases.get(document)
        self._check_owner(lease)
        if lease is None:
            self._reserved_documents.discard(document)
            return False
        del leases[document]
        self._save(leases)
        self._reserved_documents.discard(document)
        return True

    def status(self, document: str) -> dict:
        lease = self._active().get(document)
        if lease is None:
            return {"document": document, "holder": None, "expires_at": None}
        holder = "this_session" if lease["owner"] == self.client_id else "another_session"
        return {"document": document, "holder": holder, "expires_at": lease["expires_at"]}
