# Mac fork 0.2

Writes now require `vw_bind_document(path)` in each MCP client session. The
path must be an absolute saved `.vwx` path matching the active document.
The bridge checks this path again immediately before each write job. The
journal uses full paths so equal filenames in different folders stay separate.

Set `VWMCP_ALLOWED_PROJECT_ROOT` in the MCP environment to a project directory;
files outside it cannot be bound for writing. This is a configurable workflow
guard for trusted clients, not a sandbox for arbitrary Python.

All tools except `vw_doctor` acquire a macOS interprocess lock for the entire
operation, including verification and journaling. An unfinished `.running`
job blocks further calls, even after a client timeout. `vw_doctor` can still
report these jobs. Never delete a running marker or repeat a write until the
previous operation's outcome has been inspected. This release does not yet
provide automatic recovery of interrupted writes or full rollback of Python.

## Two clients

For a multi-step edit, bind the saved project and call
`vw_acquire_write_lease` before reading the objects you plan to change. The
lease defaults to five minutes. Call the same tool before expiry to renew it,
and call `vw_release_write_lease` after verification. A lease is associated
with a full project path and the server process that acquired it.
`vw_write_lease_status` shows the holder and expiration without a CAD job.
If a lease expires while a client is working, that client must reacquire it
and re-read the affected objects before continuing. A different client can
take over after expiry even if the original client has disconnected.

Use separate, updated MCP server sessions with the same `VWMCP_HOME`.
Reconnect every client after updating the server. An older running server
does not check leases. While leased, other updated clients may read the
project, but MCP writes, including `vw_revert_last`, are refused. Direct
Vectorworks edits are outside the lease. The undo journal is shared by
document.

Two saved projects can be leased independently. One Vectorworks instance
executes commands serially against its active document. Bring the intended
project to the foreground and check `vw_document_info` before reading,
then bind that project before writing. If the foreground changes, the
bridge refuses a write to the wrong file. Automatic switching would require
document selection and path verification under the same lock, including
for reads. Concurrent CAD execution requires separate Vectorworks sessions,
each with its own configured bridge.

`vw_doctor` checks local state without invoking Vectorworks. `vw_ping` checks
the menu command and bridge/server compatibility; binding refuses an older
bridge. Install the matching plugin and reconnect clients when upgrading.
The Python module may be cached by Vectorworks; restart through your usual
launcher after saving documents if the live bridge version remains old.

Development: `uv sync --group dev`, `uv run pytest -q`, `uv build --wheel`.
Test live only on a saved copy in the configured project directory. Keep
production installed from a built wheel, separate from the development tree.

Bridge protocol 2 rejects clients from release 0.1 before executing their code.
Reconnect every Codex chat after deployment; cached 0.1 servers cannot write.

## Upstream pilot

The pilot takes the offline script checker from upstream `29ea806b` and keeps
this fork's bridge, document binding, operation lock and write leases.
`vw_lint` uses Python 3.9 syntax and retains the fork's empty-handle check.
The bundled signature table is from Vectorworks 2027. On 2026 use
`vw_vs_lookup` for the installed application's signatures. The 2027 sweep
is advisory on 2026.

The pilot also combines the document binding checks into a single CAD job.
`vw_find_objects` pushes supported class, layer and type predicates into
Vectorworks and then rechecks the filters exactly. Test before deploying
on the supported Vectorworks build, including non-Latin class and layer
names. Measure total request time and time inside Vectorworks separately
on a saved test drawing before and after the change.

`vw_job_status(job_id)` can be used after a timeout even when CAD operations
are blocked. It reports whether a job was queued, claimed, withdrawn before
execution, or finished. The last 128 server receipts keep timing and outcome
metadata only. Total time includes dispatch and waiting for the result;
trigger time covers the Mac-side trigger, and Vectorworks time comes from
the in-app bridge. A late result can be inspected without resending the job.
A finished script, including one reporting an error, is not proof of an
all-or-nothing edit. Verify the document before retrying a write.
