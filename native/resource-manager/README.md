# Vectorworks Resource Manager native command

This optional menu bundle for Vectorworks 2026 uses the vendor's Resource
Manager catalog and download API. It does not modify the open drawing. The
configured Python MCP retains the document binding, write lease, import and
placement logic.

Build for the architecture of the installed Vectorworks application. Obtain
the licensed 2026 macOS SDK from Vectorworks. The build needs the SDK headers,
release Mac libraries and the SDK `BuildVWR` utility. The driver uses the
Apple developer tools selected by `xcrun` and produces a local development
bundle. It does not install any files into Vectorworks.

The standalone builder was verified on Apple Silicon with Command Line Tools,
the vendor's SDK2026 headers and release library, and a macOS 14 deployment
target. The resulting arm64 bundle passed `codesign --verify --deep --strict`.
Full Xcode is optional for this builder. Vectorworks lists Xcode 16.2 for
the standard SDK 2026 sample projects.

```sh
python3 native/resource-manager/build.py \
  --sdk /absolute/path/to/SDK2026 \
  --output /absolute/build/path/VWMCPResourceManager.vwlibrary
```

Add the verified bundle to the 2026 user Plug-ins folder, then restart
Vectorworks after any document work completes. Expose **MCP Resource Manager**
from the **MCP** category in the active workspace. The command does nothing
when opened manually without a request. Vectorworks needs a working online
catalog and the user's normal library permissions. Sign in through
Vectorworks itself if the library requires it.

The local bundle is ad-hoc signed. Vectorworks may identify it as **Unknown
Developer** until it is built with vendor-issued plug-in credentials. The
user must review and approve a startup prompt for this specific development
bundle if Vectorworks requests approval. Leave the application's plug-in
verification settings enabled. Successful signing only checks macOS bundle
integrity, so command visibility and live catalog access still need testing
in Vectorworks.

The existing MCP sets `VWMCP_RESOURCE_REQUEST` only during the command. Its
value points to `request.json` in a private user-owned directory, with mode
`0700` for the directory and `0600` for the file. The command writes
`response.json` beside it using an atomic rename.

- Search sends `{ "protocol": 1, "operation": "search", "query": "Robe Pointe", "type_code": 16 }`.
  It returns up to 100 candidates with `name`, `file_path`, and `type_code`,
  plus a `truncated` flag.
- Download sends `{ "protocol": 1, "operation": "download", "name": "...", "file_path": "...", "type_code": 16 }`.
  Use the exact candidate from search. The native command verifies the
  catalog and the selected source before it downloads one library file.
  It returns `name`, `type_code`, `path` to the local file, and `was_online`.
- Every response has `protocol` and `ok`. Errors also have an `error` code and
  a `message`.

Run the end-to-end check on an already saved test drawing. Confirm that the
candidate is licensed and online, search and download once, and verify
that the existing MCP reads the downloaded file from an approved libraries
root. A catalog hit and a successful download are separate outcomes.
