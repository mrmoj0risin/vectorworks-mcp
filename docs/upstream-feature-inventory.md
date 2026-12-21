# Upstream integration inventory

Snapshot checked against the upstream remote on 2026-12-05. The comparison is
from fork point `4392803e421a684386207dec1d6852eaf16a090c` to
[`29ea806bda69b362a6813a1b83759b3444faced8`](https://github.com/giorgiomoroder/vectorworks-mcp/commit/29ea806bda69b362a6813a1b83759b3444faced8),
with fork `origin/main` at
[`aac6856128fecd94e5dfd5368bd863c363e2b82f`](https://github.com/mrmoj0risin/vectorworks-mcp/commit/aac6856128fecd94e5dfd5368bd863c363e2b82f).
The branches have diverged by 5 fork commits and 111 upstream commits. The
upstream diff from the common base changes 83 files. The latest upstream tag
is [v0.2.1](https://github.com/giorgiomoroder/vectorworks-mcp/releases/tag/v0.2.1)
at `82c7ff68`; main adds another 23 commits.

This inventory distinguishes tools and behavior from packaging and
documentation. A proposed port or an isolated test is not an installed tool.
The target for live validation is Vectorworks 2026 build 31.3.0 on this Mac.
Upstream's later live results on 31.7, 2027 and Windows are useful evidence,
but do not validate this installation.

## Tool coverage and port sequence

All 42 upstream-only MCP tool names are listed below. Shared tool behavior is
tracked separately. Status is relative to fork `origin/main`; work on this
integration branch has to pass the indicated acceptance checks.

| Batch | Upstream features | Status and prerequisites |
| --- | --- | --- |
| 1. Libraries | `vw_list_library`, `vw_import_resource` | In integration. Carry application and user library paths, locale and Unicode handling, exact resource-name lookup, and the native importer. Keep the write lease and bound-path check, avoid replacing an existing resource, and test real imports and dependent symbols. This upstream feature covers files already present locally only. |
| 1. Spotlight checks | `vw_mvr_check` | In integration. Use the latest GDTF type-ID behavior including the all-zero field exception for linked fixtures. Test missing fields on 2026 and preserve a whole-document check before position filtering. The existing positions tool also has the backward-compatible by-name summary. |
| 2. Document and visual inspection | `vw_list_documents`, `vw_open_document`, `vw_switch_document`, `vw_screenshot`, `vw_point_to_world`, `vw_set_view` | Pending adaptation. Take tab discovery, version-specific window matching, dialog detection, view fit and coordinate mapping. Use exact saved paths inside the permitted root and serialize open/switch and follow-up verification under the shared lock. Invalidate old bindings after a switch. Test same basenames, background tabs, converted files and Screen Recording permissions. |
| 2. Plan inspection | `vw_export_geometry`, `vw_render_layers` | Geometry export is in integration with bounded scans and output. Layer rendering is pending adaptation and must verify layer/view restoration after capture. Geometry export returns exact data for supported 2D types, view bounds for other objects. Add actual extrusion-profile extraction before applying it to stage edits. |
| 3. Drawing lifecycle | `vw_create_layer`, `vw_create_class`, `vw_create_pio`, `vw_move_objects`, `vw_rotate_objects`, `vw_duplicate_objects`, `vw_delete_objects`, `vw_rename_layer`, `vw_rename_class`, `vw_delete_layer`, `vw_delete_class`, `vw_duplicate_layer`, `vw_set_vertices`, `vw_save_document` | Pending guarded port. Resolve UUIDs and verify all operands before writing. Test journal behavior and intentional deletion separately. Upstream’s vertex writer applies to 2D polygons and polylines; it does not update an extrusion profile and its associated geometry atomically. Save remains in place. |
| 3. Classes and sheets | `vw_apply_class_standard`, `vw_create_sheet` | Pending guarded port. Keep conflict checks, all-or-nothing class creation and selection restoration. Verify title block records after creating a sheet; use a follow-up only on versions that require it. |
| 4. Entertainment drawing | `vw_insert_truss_run`, `vw_insert_truss_path`, `vw_list_truss`, `vw_insert_lighting_devices`, `vw_insert_hoists`, `vw_list_hoists`, `vw_insert_stage_decks`, `vw_insert_stage_steps`, `vw_insert_stage_ramp`, `vw_insert_soft_goods`, `vw_insert_platform`, `vw_insert_band` | Read-only truss and hoist inventory is in integration. Native Lighting Device insertion from an in-document fixture symbol is in the Spotlight preview. Other insertion tools are pending. Adopt F34 record-based placement, path alignment and fit, towers and offset. Read actual resource or plug-in names and record parameters on 31.3. Use native insertions, keep selection and active layer, and verify placement, dependencies and undo for grouped inserts. |
| 5. Data exchange | `vw_import_hookup`, `vw_lightwright_snapshot`, `vw_lightwright_patch` | CSV/TSV dry run and guarded apply are in the Spotlight preview. For Lightwright use sparse, verified patches and retain backup and inverse semantics. Validate project paths and sidecar destinations. External file changes need their own undo. |

Key upstream references: library and drawing tool group `7710560`, `3144713`,
`ef9acbb`; [document work](https://github.com/giorgiomoroder/vectorworks-mcp/pull/2)
and `4a9abdf`, `c64c75f`; [plan work](https://github.com/giorgiomoroder/vectorworks-mcp/pull/3);
visual mapping `cb41afe`, `2ee6263`, `3fe7c71`, `2d9ca7a`; lifecycle
`620f024`; decks/steps/ramp/soft goods `4e2899f`, `94a4fdd`, `62c5732`,
`66fbaa6`; platform and band `270cf53`, `34b4c04`; truss/hoists
`8739c11`, `530f7f5`, `632633c`, `d6f7e6a`, `f9e2fb1`; class/sheet
`a148a24`, `378e41e`; MVR and positions
[PR #6](https://github.com/giorgiomoroder/vectorworks-mcp/pull/6) and `f41648b`;
hookup `3996640`; Lightwright `b7f7d2b`.

## Shared tools and runtime changes

| Upstream behavior | Integration decision |
| --- | --- |
| Optional `document=` by name, document remembered across a job, one app per configured version (`b1f1295`, `a6d3af1`, `3008d02`) | Keep our mandatory binding to the canonical saved path, allowed root, interprocess controller lock, and write lease. Bring named app/version detection and richer error reporting alongside them. Avoid a second live bridge. |
| Claim/cancel by rename, timeout phases, liveness, helper cache, housekeeping (`ba32b9b`, `dcac1c1`, `3008d02`) | Already have a job status/timing receipt, protected unfinished writes and selective object criteria. Port cancellable unclaimed work and SHA-verified helper caching incrementally; late claimed writes remain blocked until their outcomes are understood. Test competing clients and expiry before deployment. |
| Offline lint, `lint` / `dump-api` CLI, runtime type/safety proxy and tables (`efa382e`, `7ebbf02`, `255ebab`, `3008d02`, `ef9acbb`) | Offline syntax/loop lint and upstream advisory data already present. Preserve live `vw_vs_lookup` for 31.3. Runtime proxy/CLI enhancements are pending. Validate actual signatures, variadic handling, color indices and modal calls before enabling enforcement; retain attribution in `NOTICE`. |
| Start screen, Script Errors, Error Output, setup diagnostics (`819444c`, `3f38e8d`, `9113933`, `7898719`, `4cb6860`) | Read-only Script Errors detection and Error Output reporting are in the Spotlight preview. Start screen detection remains pending. Keep workspace and binary installation separate from routine diagnostics. |
| Raw Python timeout, optional script file, undo newly created objects (`b753e04`, `b5a76f9`, `c160579`) | Our raw scripts remain guarded by the lease and an undo-journal barrier. Bound path validation and explicit rollback still apply. Only add cleanup for tracked newly created objects when a full pre/post scan is acceptable; it cannot undo arbitrary mutations, and should never silently clear the barrier. |
| PIO record discovery and return-schema changes (`c160579`), `vw_list_positions` summaries even when no position object exists (`c0d2cad`) | Port optional record discovery and position summaries as backward-compatible additions. Keep the established arguments and outputs for current tools. |
| 2027 repaint/PIO refresh and view fixes (`cf0de24`, `1220a65`, `28b5a4d`) | Port version-dependent behavior after live checks. Avoid an extra redraw or refresh job on every 2026 write when the operation already updates. |
| Packaged Run Job, Windows Listen, Claude installer/MCPB/skill, tool groups, CI and docs (`e69fae5`, `513a71f`, `c31ea29`, `e00394d`, `37ff6dd`, `be90fb7`, `b2c7079`) | Keep as packaging/platform slices, separate from Mac tool ports. Retain the local command/transport; if adding Windows later, design equivalent interprocess protection before exposing WRITE. Do not install or reconfigure the current bridge while testing isolated code. |

The upstream request format uses `protocol` and `document`; the deployed fork
uses `protocol_version`, `expected_document` and `allowed_root`. Mixing the
upstream and fork server/plugin can reject valid work or silently lose the
fork's document guard. Use feature ports on the fork's protocol. Preserve the
existing checks for timed-out writes and multi-chat contention.

## Comparison with other implementations

Checked 2026-12-11 against the integration branch `02c2a97a` and Giorgio
`29ea806b`. The integration branch already has MVR preflight, local library
access, read-only truss and hoist inventory, 2D geometry export and the
experimental native Resource Manager workflow. Win/Mac UI behavior and
availability of installation-specific resources need live verification.

| Source | Useful behavior to adapt | Validation on this Mac |
| --- | --- | --- |
| Giorgio Spotlight | Native Lighting Devices from existing library symbols, CSV/TSV hookup preview, and prompt identification of script errors. Next, adapt native truss paths and towers before stage platforms and deck layouts. | Verify insertion and undo with a real fixture symbol on 31.3.0. For truss, read back endpoints, linked system, trim and piece count. Test stock and customized libraries. [Fixture conversion](https://github.com/giorgiomoroder/vectorworks-mcp/commit/e0cc98e2ef24f62fa328f69146f530c47f79aa1c), [hookup](https://github.com/giorgiomoroder/vectorworks-mcp/commit/3996640deeb9fe028bf2e95eb4192f802611aab0), [script errors](https://github.com/giorgiomoroder/vectorworks-mcp/commit/9113933dedb1f0ecc2897a4bd759cc1642608102), [truss paths](https://github.com/giorgiomoroder/vectorworks-mcp/commit/530f7f5ba0a9cc3105e98c02477454da9204bb1c) |
| Keystone | Reusable 2D drawing checks and DWG cleanup. The direct trigger uses VectorScript `PythonExecute` and could remove the menu setup step. | Start with read-only checks on geometry already exported by the fork. Compare direct trigger behavior on 31.3.0 with the existing menu command, including undo, dialogs and startup. [2D tools](https://github.com/seraphinernst4/vectorworks-2d-mcp), [trigger](https://github.com/seraphinernst4/vectorworks-2d-mcp/blob/main/docs/architecture.md) |
| Steven Morgan | Validate `vs.*` argument and handle types at runtime and expose job rollback status. The fork already uses the 2027 sweep in static lint. | Use 31.3.0 signatures and test only the calls the fork actually uses before enforcing checks. The donor's atomic undo runs in its 2027 native plug-in. Treat that behavior as an acceptance target for a separate experiment. [Runtime and undo](https://github.com/stevenmorgan94/vw-mcp), [2027 API sweep](https://github.com/stevenmorgan94/vw-mcp/blob/main/docs/sweep/README.md) |
| Vicquick | Criteria-based Vectorworks worksheets and typed 2D/3D operations. Document routing is an architecture reference for scheduling work per project. | Adapt relevant tools to the fork's exact saved-path guard. The donor's native background palette is Windows-specific. [Tool groups](https://github.com/vicquick/vwx-mcp), [document routing](https://github.com/vicquick/vwx-mcp/blob/main/docs/ARCHITECTURE.md) |
| Vectorworks 2027 Update 2 | Vendor-supported local MCP beta, with object editing and command execution. | Re-evaluate the tools and document safeguards with a 2027 subscription and beta access. [Release notes](https://www.vectorworks.net/en-US/newsroom/2027-update-2), [beta requirements](https://www3.vectorworks.net/mcp-server-public-beta-group) |

For visual verification, prioritize window capture before pixel-to-world
mapping. Check the Vectorworks process, exact project path and active view
before using any screen coordinates to place objects. Calibrate per viewport,
view rotation and display scale. [Upstream mapping](https://github.com/giorgiomoroder/vectorworks-mcp/commit/cb41afedb707c5024c02624d879f05f18713dffc)

### Spotlight preview acceptance on Vectorworks 2026 Update 3

1. Bind a saved test drawing and acquire its write lease. Import an exact
   fixture symbol and call `vw_insert_lighting_devices` at two supplied points.
   Use `vw_list_lighting_devices` to confirm that both are Lighting Devices.
   Compare the coordinates, symbol data and numbered fields with the tool's
   return values.
2. Preview a CSV/TSV hookup for the new fixtures with `vw_import_hookup`.
   Check for unique matches, then apply the same file and read back addresses.
   Run `vw_mvr_check` and undo the hookup with `vw_revert_last`. Undo again to
   remove the fixture batch. Confirm that the imported symbol definition stays
   available.
3. If Vectorworks is already showing Script Errors, check whether the next
   tool call identifies the alert and reports the current Error Output. Test
   normal dispatch with the alert closed. Detection depends on window metadata
   and on Accessibility for a generic Vectorworks window title.

## Weekly backlog

Reviewed 2026-12-21 against fork `main` (`a4084c7`),
`codex/upstream-library-integration` (`02c2a97`) and
`codex/mac-spotlight-improvements` (`87c467e`). The last commit changed this
inventory. Code and tests in those branches still match the December 14 review.
Live results below refer to upstream authors' setups.

| Priority | Candidate | Fork coverage and acceptance target | Source and validation |
| --- | --- | --- | --- |
| P1 | Read-only ConnectCAD inventory and signal tracing | Missing across the three branches. Add a path-checked snapshot of devices, sockets and recorded circuits for AV signal-flow checks. Follow a route through an exact shared IO socket and report ambiguous endpoints. Verify it reads a sample on 2026 Update 3 without dirtying the drawing. | [bcecilpgh PR #1](https://github.com/bcecilpgh/vectorworks-mcp/pull/1), merged December 9. Donor tests cover cycles, fan-out and ambiguous names. The author read 39 devices, 345 sockets and 99 circuits and traced two recorded hops in a real AV drawing copy on macOS 2026 Update 7. |
| P1 | Report Script Errors in the job that caused them | Partial in the Spotlight preview. Its trigger blocks a subsequent job when the alert is already visible. Add a per-job Error Output check for errors with and without a modal window, and return a structured `script_error`. If a typed write may have modified the drawing before failing, record a revert barrier so the next undo cannot skip to an earlier write. Keep the existing guard and test stale logs, a newly logged error, argument types and undo ordering on 31.3. | [Giorgio `36778846`](https://github.com/giorgiomoroder/vectorworks-mcp/commit/36778846d67212216745e75ef3091005ff3cb02e), [undo fix `b06ffad`](https://github.com/giorgiomoroder/vectorworks-mcp/commit/b06ffad412905544829774830f95cee9ec73c3f1), [December 16 live results](https://github.com/giorgiomoroder/vectorworks-mcp/commit/a6b543e2e3042fd4c671ca960d75cbf049d69883). Regression tests and live verification on VW 2027, including a logged error without a dialog. Bridge 0.2.2 remains untagged. |
| P2 | Create and verify a single native ConnectCAD circuit | Missing across the three branches. After read-only support, stage an exact worksheet under the saved-path guard and verify actual attachment at both sockets plus persistence after reopen. Keep the native picker and cleanup tied to the originating job. Treat the donor's single-circuit, top-level and version restrictions as the initial compatibility limits. | [bcecilpgh PR #1](https://github.com/bcecilpgh/vectorworks-mcp/pull/1), [PR #2](https://github.com/bcecilpgh/vectorworks-mcp/pull/2). The author verified native HDMI and LINE on disposable drawings using macOS 2026 Update 7. LINE was verified December 10. Update 3 and general production drawings remain to be tested. |
| P2 | Identify the dialog that a claimed job is waiting on | Partial. The fork exposes job status and blocks further operations while an unfinished job is claimed. Extend the status with the confirmed modal title, job ID and elapsed time. Keep the current timeout and write protection until live behavior is known. See the existing runtime and undo entry above for the separate rollback experiment. | [Steven Morgan PR #39](https://github.com/stevenmorgan94/vw-mcp/pull/39), merged December 7. The author demonstrated Object Preferences reporting and native rollback on VW 2027 build 32.2.0. The relay's extended wait and progress notifications were not exercised in that run. |
| P2 | Import an exact GDTF fixture type and assign an explicit DMX mode | Partial. The integration branch checks MVR and imports Vectorworks symbols. The Spotlight preview creates devices from an existing fixture symbol. Add a separate typed path to import a local `.gdtf`, resolve its exact type and mode, and verify assignment and footprint after insert. Check SDK or scripting support on 2026 Update 3 before opening writes. | [Official Spotlight tool reference](https://github.com/Vectorworks/developer-ai/blob/main/MCP/v2027.2/ObjectsSpotlight.md#importgdtf). The vendor documents this workflow for 2027 Update 2. Transfer to 31.3 remains unverified. |
| P2 | Preview cleanup of imported 2D venue plans | Partial. The integration branch exports 2D geometry. Add a dry-run list and image of proposed changes for duplicates, overlapping or fragmented lines and small remnants. Preserve original geometry and class styles until apply. Verify results and undo on an imported venue plan in 31.3. | [Keystone 0.9.1](https://github.com/seraphinernst4/vectorworks-2d-mcp/commit/edc310119885a9112e5eff8d62142190baad1736), published as an MCPB in Git on December 14. Tests cover cleanup. Its author verified applying and undoing cleanup on macOS VW 2026 Update 7. |
| P2 | Scaled PDF export of a plan or selected area | Missing across the three branches. Use a temporary sheet and viewport at the requested paper size and scale. Confirm the settings once per session, measure the output scale, then remove the owned temporary objects and restore the active layer. | [Keystone PDF code](https://github.com/seraphinernst4/vectorworks-2d-mcp/blob/edc310119885a9112e5eff8d62142190baad1736/src/vwmcp/export.py), [December 14 live notes](https://github.com/seraphinernst4/vectorworks-2d-mcp/blob/edc310119885a9112e5eff8d62142190baad1736/docs/vs-notes.md#sheets-viewports-pdf-export-hatches-symbols-from-files-09-live-2026-12-14-vw-2026-u7). Author measured 199.7 × 99.8 mm for a 20 × 10 m control at 1:100 on macOS VW 2026 Update 7. Verify on Update 3. |
| P2 | Bring a PDF venue plan into a preview layer | Missing across the three branches. Start with vector PDF linework, explicit scale and a visual preview. On apply use the fork's saved-path guard and journal and preserve class assignments. Verify dimensions against a known distance before using the plan for placement. | [gongchenra connector 2.13.0](https://github.com/gongchenra/vectorworks-mcp-connector/commit/0882b2db), newly public December 19. Code and preview self-test for macOS VW 2026, update level unspecified. Vector PDF extraction uses PyMuPDF. |
| P3 | Read-only checks for the production drawing set | Missing across the three branches. Report duplicate sheet numbers, inconsistent event or project identifiers, title-block and sheet-index discrepancies, and references to missing sheets. Verify on an AV drawing set with custom title blocks in 31.3. | [gongchenra `vw_qa` implementation](https://github.com/gongchenra/vectorworks-mcp-connector/blob/0882b2db/tools/qa_sheets.py). Changelog 2.13.0 expands cross-sheet checks to alternative project-number field names. Check live against the user's templates. |
| P3 | Render selected layers to PNG without screen capture | Missing across the three branches. Evaluate the Windows donor's temporary-symbol render for 3D views, as a companion to the existing layer rendering proposal. Confirm the APIs and temporary-object cleanup on a scratch file on Mac VW 2026 Update 3. | [Persephone-Pomegranate](https://github.com/Persephone-Pomegranate/vectorworks-mcp/commit/fa7fdd74), newly public December 15. The donor targets Windows VW 2025 and includes an end-to-end fake-`vs` test. Mac and the user's build remain unverified. |

For the existing Soft Goods insertion item, include a nonzero-origin test.
Giorgio now stores the path relative to the insertion point and verified the
center and length live on VW 2027 on December 16. The insertion tool is still
absent in the three fork branches. [Offset fix and regression test](https://github.com/giorgiomoroder/vectorworks-mcp/commit/b06ffad412905544829774830f95cee9ec73c3f1)

## Cloud acceptance case

Cloud discovery/download is a separate capability from the 42 existing
upstream tools. On a licensed 2026 installation, use Resource Manager’s
available online catalog to find the RB library or exactly named RB Point
without an internet search or locally generated geometry. Choose an
unambiguous resource, download the required library through Vectorworks,
confirm it is local, and check the exact symbol name and type. Then import
into the bound project and place four instances if their locations were
supplied. Report ambiguity, unavailable access, failed download or missing
placement coordinates rather than substituting a resource. Verify source,
count and coordinates before reporting success. The complete cloud path
requires a live, licensed integration test.
