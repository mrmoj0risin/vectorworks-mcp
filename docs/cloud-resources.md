# Cloud resources through Vectorworks

The existing Python bridge can read a resource list from a local `.vwx`
library and import an item from that list. This is distinct from searching
the online Vectorworks catalog or downloading a library file. In Vectorworks
2026 (31.3.0), the live Python API exposes `BuildResourceListN`,
`ImportResourceToCurrentFile` and `RefreshResManager`. The last function
refreshes the Resource Manager, including its online listing. It does not
list the search results or download a selected file. A live API lookup
for download functions returned no entries.

## Supported native approach

Vectorworks documents the user-visible download in
[Resource Manager: File browser pane][resource-manager]. The public Vectorworks
2026 C++ SDK has matching primitives:

1. Query `IResourceManagerContent::GetSearchResults` with
   `SRMSearchMode.fSearchPhrase`. Results carry resource names, types, and file
   paths. The SDK describes this as the same search logic used by Resource
   Manager. Return candidates with the source file and exact resource name
   so identical names from different files stay distinguishable.
2. Resolve the selected name and file with `SetSelectedItemText(name, filePath)`
   and read `GetCurrentSelection`. Its `SResourceSelection` includes
   `fOnlineFile`, `fLibraryID` and `fFilePath`. Validate it against the
   chosen candidate. Test on an uncached library that a result can be
   selected programmatically without opening a palette or popup.
3. If the selection is online, call `ISDK::DownloadLibraryFile` with the
   library ID and the exact relative folder and file name from Vectorworks.
   Set `SDownloadParams.sdpShowErrors = false` and report the SDK status to
   the caller. On success it returns an identifier for the downloaded file
   on disk. Use that location for the local resource import. Verify it exists
   and comes from a Vectorworks library root before proceeding.
4. Use the existing document guard and macOS operation lock for model changes.
   Check the same project path and resource identity immediately before
   import. If the name is ambiguous or has a conflicting definition, return
   the candidates or conflict without placing a symbol. Place instances using
   the imported resource, its exact type, and explicit positions.

SDK references: [Resource Manager content interface][sdk-content] and
[SDK download and error types][sdk]. The native command would be an
in-app component of the configured MCP, using its existing job queue
and document protections. SDK code should execute in Vectorworks' supported
application context. The headers do not specify whether download blocks or
whether its output path is immediately usable, so measure this before
settling the trigger and timeout behavior. If a download exceeds the MCP
wait, track its outcome by job ID before scheduling more work.

## Acceptance on macOS

Use Vectorworks 2026 and a saved test document under the configured project root.
Use a legitimately accessible RB library file that has not been downloaded
before. Search for the exact RB Point resource, show the matched library and
resource type, download just that file using Vectorworks, and verify the resulting
file. Confirm the document still matches, import the definition, then place
four instances and verify by exact definition and UUID. Also verify behavior
offline, when there is no match, on multiple exact matches, and when the
active document changes in the middle of the sequence.

There is no verified native build or live download here yet. This Mac has
Apple Command Line Tools; `xcodebuild` reports it requires Xcode. The official
SDK example projects for macOS are Xcode projects. The above workflow is a
design to validate with that toolchain, not a current MCP capability.

[resource-manager]: https://app-help.vectorworks.net/2026/eng/VW2026_Guide/ResourceManager/Resource_Manager_File_browser_pane.htm
[sdk-content]: https://github.com/VectorworksDeveloper/SDKExamples/blob/master/VectorworksSDK/SDK2026/SDKLib/Include/Interfaces/VectorWorks/Extension/IResourceManagerContent.h
[sdk]: https://github.com/VectorworksDeveloper/SDKExamples/blob/master/VectorworksSDK/SDK2026/SDKLib/Include/Interfaces/VectorWorks/ISDK.h
