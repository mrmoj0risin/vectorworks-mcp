# Vectorworks MCP

This [Vectorworks MCP fork](https://github.com/giorgiomoroder/vectorworks-mcp)
connects Codex to the open Vectorworks drawing on macOS. Read and edit
Spotlight device data, query drawing objects and run Vectorworks Python.
The main branch has been tested on Vectorworks 2026 Update 3 on macOS.

## What's different in this fork

- **Project binding.** Every write checks the active drawing against the saved
  project's full path. An optional project root limits which files can be bound.
- **Coordination across chats.** A shared queue serializes CAD commands, and
  a write lease reserves a project for a sequence of edits.
- **Preflight and diagnostics.** Check Python before running it and inspect
  job outcomes and timing after a timeout. A claimed unfinished job blocks
  new CAD commands while its outcome is unknown.
- **Faster object search.** Push supported layer, class, and type filters
  into Vectorworks, then recheck exact matches.

See [fork notes](docs/fork-0.2.md) for the details. Native Resource Manager
downloads and exact symbol import with batch placement are in
the [integration branch](https://github.com/mrmoj0risin/vectorworks-mcp/tree/codex/upstream-library-integration).
The cloud workflow is awaiting live catalog validation.

> Example asks, once it's set up:
> - "List every device on the 1E with its channel and color."
> - "Which devices have no position? Which position names have no position object?"
> - "Renumber channels on FOH TRUSS 101 to 127 in unit-number order."
> - "Move FOH TRUSS units 1–6 to universe 2, starting at address 1."
> - "Give me a channel hookup as CSV on my Desktop."
> - "Undo that last change."

---

## Install for Codex on macOS

You need Vectorworks 2026, Codex, Git, and [uv](https://docs.astral.sh/uv/).

### 1. Install the server and the Vectorworks bridge

```bash
git clone https://github.com/mrmoj0risin/vectorworks-mcp.git
cd vectorworks-mcp
uv sync --locked
uv run --locked vwmcp install-plugin --vw-version 2026
```

This installs the bridge into
`~/Library/Application Support/Vectorworks/2026/Plug-ins/vwmcp/`.
If you're updating an existing setup, use the server and bridge from the same
revision. Save your drawings before restarting Vectorworks to load the bridge.

### 2. Add the "MCP Run Job" menu command in Vectorworks

If **MCP Run Job** is already in your workspace, keep that command. Otherwise:

1. **Tools ▸ Plug-ins ▸ Plug-in Manager…** ▸ **Custom Plug-ins** tab ▸ **New…**
2. Choose **Command**, name it exactly **`MCP Run Job`**, click **OK**.
3. With it selected, click **Edit Script…**, set **Language: Python**, and paste:

   ```python
   from vwmcp import vwmcp_bridge
   vwmcp_bridge.run_pending()
   ```

   Click **OK**, then **Close**.
4. **Tools ▸ Workspaces ▸ Edit Current Workspace…** ▸ **Menus** tab. Find
   **MCP Run Job** in the left list (under *Miscellaneous*) and drag it into
   any menu on the right, e.g. **Tools**. Click **OK**.

Test it: choose **Tools ▸ MCP Run Job**. Nothing visible happens, and no
error appears. That's correct; there's no work queued yet.

### 3. Connect Codex

Run this from the checkout directory if `vectorworks-macos` isn't already
configured. Use the absolute path of your saved projects folder.

```bash
codex mcp add vectorworks-macos \
  --env "VWMCP_ALLOWED_PROJECT_ROOT=/absolute/path/to/Vectorworks Projects" \
  --env "VWMCP_APP=Vectorworks 2026" --env VWMCP_TIMEOUT=60 \
  -- "$PWD/.venv/bin/vwmcp"
```

Codex stores this in `~/.codex/config.toml`. Edit the existing entry instead of
registering another server if you're updating an installation. Restart Codex,
open a saved drawing, and ask Codex to call `vw_ping` and `vw_document_info`.
If macOS prompts for permission to control Vectorworks, allow it for the
client you're using. Before the first edit, call `vw_bind_document` with
the saved drawing's full path. For a multi-step edit, acquire a write lease
and release it after verification. [Codex MCP configuration](https://developers.openai.com/codex/mcp)

---

## Tools

| Tool | What it does |
|---|---|
| `vw_ping` | Bridge alive? Vectorworks version, open document, bridge version check |
| `vw_document_info` | Units, active layer/class, counts, selection size |
| `vw_list_layers`, `vw_list_classes` | Layers (design/sheet, visibility) and classes |
| `vw_get_selection` | Selected objects: type, name, class, layer, bbox, records |
| `vw_find_objects` | Find by class, layer, type, plug-in, record field value, name |
| `vw_get_record`, `vw_set_record` | Read/write record fields or plug-in parameters |
| `vw_list_symbols`, `vw_insert_symbol` | Symbol definitions by name/folder; place one at x, y(, z) |
| `vw_list_lighting_devices` | Every Lighting Device: unit, channel, address, purpose, position, type, color, gobo, focus… |
| `vw_set_lighting_device_fields` | Bulk edit by position + unit number, channel, or uuid |
| `vw_insert_lighting_devices` | Place an exact fixture symbol already in the drawing as native Spotlight Lighting Devices at supplied coordinates |
| `vw_import_hookup` | Preview a CSV/TSV patch, then apply it to uniquely matched fixtures with readback |
| `vw_list_positions` | Positions with their devices, plus unassigned devices and orphan position names |
| `vw_lighting_device_report` | Paperwork export (CSV or JSON), naturally sorted |
| `vw_bind_document` | Bind writes to the full path of the active saved drawing |
| `vw_acquire_write_lease`, `vw_write_lease_status`, `vw_release_write_lease` | Reserve a project for a series of edits |
| `vw_job_status`, `vw_doctor` | Inspect job status, timing and bridge health |
| `vw_revert_last` | Revert the latest supported MCP edit in this drawing |
| `vw_exec_python` | Run any Vectorworks Python (`vs.*`) and get stdout, value, traceback |
| `vw_lint` | Check Python 3.9 syntax, common handle loops and known `vs.*` pitfalls without running Vectorworks |
| `vw_vs_lookup` | Search the `vs.*` API of *your* Vectorworks, with signatures |

## Your drawing data and NDAs

**What the client can receive:** tool outputs may contain object names,
fixture lists, DMX data, coordinates, drawing paths and other project details.
The bridge does not upload the drawing file. Review the data handling terms
and settings of the client you use, and limit tool output to the data you
need for confidential work.

**What stays local:** the bridge runs entirely on your Mac. Requests and
results pass through `~/.vwmcp/` by default. The server returns tool outputs
to its MCP client.

## Good to know

- **Undo.** Vectorworks can group consecutive scripted edits into one Cmd-Z
  step. `vw_revert_last` replays the journal for supported typed edits.
  Raw Python writes leave a journal barrier and require separate recovery.
- **Bulk edits are all-or-nothing.** If any device in a bulk edit can't be
  found or any field name is wrong, nothing changes. Unit numbers repeat per
  position, so give the position too.
- **Addresses.** Spotlight treats *UniverseAddress* (e.g. `2/101`) as the
  source of truth. Edits to Universe or DMX Address are applied through it
  automatically, and the tool re-reads each device afterwards and reports
  anything Spotlight overrode.
- **Dialogs can block commands.** If a Vectorworks dialog is open, close it
  and inspect the job status before retrying a write.
- **Just launched?** The server refuses CAD jobs until Vectorworks has been
  open for about 30 seconds by default.
  Scripts sent while Vectorworks is still starting can crash it.
- **Log file.** Bridge errors and timeouts are logged to `~/.vwmcp/vwmcp.log`.
- **Raw Python traversals.** `vs.NextObj` can return a false `Handle(0)` at
  the end of a list. Use `while handle:` or a bounded loop with
  `if not handle: break`. The server rejects the common `while handle is not None:`
  traversal before dispatch. Once Vectorworks claims a job, the MCP timeout
  only stops the server from waiting. The running script is not cancelled.

## Troubleshooting

| Symptom | Fix |
|---|---|
| "did not pick up the job" | Open a drawing, close any dialog, and check **MCP Run Job** is in a menu (step 2, part 4). Run it once by hand; it should do nothing silently. |
| "is not running" / "still starting" | Open Vectorworks and wait a few seconds. |
| A "Script Errors" window in Vectorworks | Close it and check the function signature with `vw_vs_lookup`. |
| `vw_ping` warns about bridge version | From the same fork checkout used by Codex run `uv run --locked vwmcp install-plugin --vw-version 2026`, then restart Vectorworks and reconnect Codex. |
| Nothing happens, no macOS permission prompt | In System Settings ▸ Privacy & Security ▸ Automation, check the client's permission to control Vectorworks 2026. |
| `vw_ping` warns the Vectorworks version is untested | It may work; save first, check results, and please open an issue either way. |
| Different Vectorworks version | Match `install-plugin --vw-version` and the `VWMCP_APP` value. This fork has been tested on 2026. |

## Manual configuration

For a manual stdio entry, edit `~/.codex/config.toml`:

```toml
[mcp_servers.vectorworks-macos]
command = "/absolute/path/to/vectorworks-mcp/.venv/bin/vwmcp"
startup_timeout_sec = 30
tool_timeout_sec = 90

[mcp_servers.vectorworks-macos.env]
VWMCP_APP = "Vectorworks 2026"
VWMCP_ALLOWED_PROJECT_ROOT = "/absolute/path/to/Vectorworks Projects"
VWMCP_TIMEOUT = "60"
```

## How it works

```
Codex ──MCP──▶ vwmcp server ──writes──▶ ~/.vwmcp/jobs/<id>.json
                     │
                     └─AppleScript: run VectorScript "DoMenuTextByName('MCP Run Job')"
                                          │
Vectorworks ◀────────────────────────────┘
  MCP Run Job ▶ vwmcp_bridge.run_pending(): exec job with `vs` in scope
              ▶ ~/.vwmcp/results/<id>.json ──▶ server ──▶ Codex
```

The in-app bridge is a ~120-line "dumb executor" and rarely changes. All
logic, including the helper library run inside Vectorworks, is sent from the
server with each request. Details and the reasons for this design are in
[docs/architecture.md](docs/architecture.md); `vs.*` findings are in [docs/vs-notes.md](docs/vs-notes.md).

## Windows

This fork's install and coordination workflow has been tested on macOS.
Windows support is outside the verified setup above.

## Development

```bash
uv sync
uv run pytest            # bridge round-trips with a fake Vectorworks
uv run vwmcp             # run the server on stdio
```

Code sent into Vectorworks (`src/vwmcp/vwlib.py`, `vw-plugin/`) must stay
**Python 3.9**-compatible: that's what Vectorworks 2026 embeds.

Nothing from the Vectorworks install (stubs, SDK headers, libraries, sample
files) is included. Bring your own licensed Vectorworks.

## Related projects

[vicquick/vwx-mcp](https://github.com/vicquick/vwx-mcp) and
[SRVR-JOE/showcad-mcp](https://github.com/SRVR-JOE/showcad-mcp) (Windows,
native palette), [BhaveshY/vectorworks-mcp](https://github.com/BhaveshY/vectorworks-mcp)
(Windows, architecture), [mako-357/vectorworks-mcp](https://github.com/mako-357/vectorworks-mcp)
(C++ SDK).

## License

MIT
