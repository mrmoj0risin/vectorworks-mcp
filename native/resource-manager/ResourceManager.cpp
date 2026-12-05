#include "VectorworksSDK.h"

#include "Interfaces/VectorWorks/Extension/IResourceManagerContent.h"
#include "Interfaces/VectorWorks/Filing/IFileIdentifier.h"
#include "json/nlohmann/json.hpp"

#include <algorithm>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <stdexcept>
#include <sys/stat.h>
#include <unistd.h>

using namespace VWFC::PluginSupport;
using namespace VectorWorks;
using namespace VectorWorks::Extension;

namespace {
namespace fs = std::filesystem;
using json = nlohmann::json;
constexpr int kProtocol = 1;
constexpr std::size_t kMaxRequestBytes = 65536;
constexpr std::size_t kMaxResults = 100;

class RequestError final : public std::runtime_error {
public:
    RequestError(const char* code, const char* message)
        : std::runtime_error(message), code(code) {}
    const char* code;
};

std::string ReadText(const json& request, const char* key, std::size_t maximumLength)
{
    auto it = request.find(key);
    if (it == request.end() || !it->is_string())
        throw RequestError("invalid_request", "A required text parameter is missing.");
    auto value = it->get<std::string>();
    if (value.empty() || value.size() > maximumLength || value.find('\0') != std::string::npos)
        throw RequestError("invalid_request", "A required text parameter is invalid.");
    return value;
}

std::string AsUtf8(const TXString& value)
{
    return value.GetStdString(ETXEncoding::eUTF8);
}

TXString AsVWString(const std::string& value)
{
    return TXString(value.c_str(), ETXEncoding::eUTF8);
}

bool IsOwnedPrivateEntry(const fs::path& path, bool directory)
{
    struct stat info;
    if (lstat(path.c_str(), &info) != 0 || info.st_uid != geteuid())
        return false;
    const bool rightType = directory ? S_ISDIR(info.st_mode) : S_ISREG(info.st_mode);
    return rightType && (info.st_mode & 0077) == 0;
}

std::vector<SRMResFileInfo> Search(IResourceManagerContent& catalog, const std::string& phrase, bool exact)
{
    SRMSearchMode mode;
    mode.fIncludeRecordsOption = false;
    mode.fExactPhraseOption = exact;
    mode.fSearchActiveFile = false;
    mode.fSearchFavorites = false;
    mode.fSearchWorkgroupsLibs = false;
    mode.fSearchUserLibs = false;
    mode.fSearchVWLibs = true;
    mode.fSearchPhrase = AsVWString(phrase);
    return catalog.GetSearchResults(mode);
}

json SearchResponse(IResourceManagerContent& catalog, const std::string& query, Sint16 type)
{
    json candidates = json::array();
    bool truncated = false;
    for (const auto& resource : Search(catalog, query, false)) {
        if (resource.fTDType != type || resource.fFilePath.IsEmpty() || resource.fResName.IsEmpty())
            continue;
        if (candidates.size() == kMaxResults) {
            truncated = true;
            break;
        }
        candidates.push_back({{"name", AsUtf8(resource.fResName)},
                              {"file_path", AsUtf8(resource.fFilePath)},
                              {"type_code", resource.fTDType}});
    }
    return {{"protocol", kProtocol}, {"ok", true}, {"candidates", candidates}, {"truncated", truncated}};
}

fs::path CatalogPath(std::string source)
{
    std::replace(source.begin(), source.end(), '\\', '/');
    return fs::path(source);
}

bool SameCatalogFile(const fs::path& catalogPath, const fs::path& selectionPath, bool online)
{
    if (catalogPath == selectionPath)
        return true;
    if (!online || !catalogPath.is_absolute() || selectionPath.is_absolute())
        return false;
    // Catalog results can refer to the expected local location, while the
    // online selection carries the path relative to Libraries.
    for (auto part = catalogPath.begin(); part != catalogPath.end(); ++part) {
        if (*part != "Libraries" && *part != "Bibliotheken")
            continue;
        fs::path relative;
        for (auto suffix = std::next(part); suffix != catalogPath.end(); ++suffix)
            relative /= *suffix;
        if (relative == selectionPath)
            return true;
    }
    return false;
}

std::string DownloadFile(const SResourceSelection& selection)
{
    const auto relative = CatalogPath(AsUtf8(selection.fFilePath));
    if (relative.empty() || relative.is_absolute() || !relative.has_filename() ||
        std::any_of(relative.begin(), relative.end(), [](const auto& part) { return part == ".." || part == "."; }))
        throw RequestError("invalid_catalog_path", "Vectorworks returned an invalid relative library path.");

    auto folder = relative.parent_path().generic_string();
    std::replace(folder.begin(), folder.end(), '/', '\\');
    Filing::IFileIdentifierPtr local;
    SDownloadParams params;
    params.sdpShowErrors = false;
    const EDownloadErrors status = gSDK->DownloadLibraryFile(
        selection.fLibraryID, AsVWString(folder), AsVWString(relative.filename().string()), &local, params);

    if (status != EDownloadErrors::errNoError) {
        switch (status) {
            case EDownloadErrors::errCancelled:
                throw RequestError("download_cancelled", "Vectorworks cancelled the library download.");
            case EDownloadErrors::errFileNotExists:
                throw RequestError("library_not_found", "Vectorworks could not find the selected library file.");
            case EDownloadErrors::errConnectionError:
                throw RequestError("connection_error", "Vectorworks could not reach the online library.");
            case EDownloadErrors::errDiskAccessError:
                throw RequestError("disk_error", "Vectorworks could not save the library file.");
            case EDownloadErrors::errWrongFileVersionOrFormat:
                throw RequestError("library_format_error", "Vectorworks reported an incompatible library file.");
            default:
                throw RequestError("download_error", "Vectorworks did not complete the library download.");
        }
    }
    TXString path;
    if (!local || VCOM_FAILED(local->GetFileFullPath(path)))
        throw RequestError("download_path_unknown", "Vectorworks did not return the downloaded file path.");
    return AsUtf8(path);
}

json DownloadResponse(IResourceManagerContent& catalog, const std::string& name,
                      const std::string& source, Sint16 type)
{
    const auto matches = Search(catalog, name, true);
    const auto exactCount = std::count_if(matches.begin(), matches.end(), [&](const auto& item) {
        return item.fTDType == type && AsUtf8(item.fResName) == name && AsUtf8(item.fFilePath) == source;
    });
    if (exactCount != 1)
        throw RequestError("catalog_match_changed", "The exact resource and source were not unique in Resource Manager.");

    SResourceSelection selection;
    if (!catalog.SetSelectedItemText(AsVWString(name), AsVWString(source)) ||
        !catalog.GetCurrentSelection(selection) ||
        AsUtf8(selection.fResourceName) != name ||
        !SameCatalogFile(CatalogPath(source), CatalogPath(AsUtf8(selection.fFilePath)), selection.fOnlineFile))
        throw RequestError("selection_not_verified", "Resource Manager did not confirm the exact source and resource.");

    const auto path = selection.fOnlineFile ? DownloadFile(selection) : AsUtf8(selection.fFilePath);
    const fs::path local(path);
    if (!local.is_absolute() || !fs::is_regular_file(local))
        throw RequestError("library_not_local", "Vectorworks did not provide a downloaded library file.");
    return {{"protocol", kProtocol}, {"ok", true}, {"name", name}, {"type_code", type},
            {"path", fs::canonical(local).string()}, {"was_online", selection.fOnlineFile}};
}

json Run(const json& request)
{
    if (!request.is_object() || request.value("protocol", 0) != kProtocol)
        throw RequestError("invalid_request", "Unsupported Resource Manager request protocol.");
    const auto operation = ReadText(request, "operation", 16);
    const int type = request.value("type_code", 16);
    if (type != 16)
        throw RequestError("invalid_request", "This Resource Manager command currently supports symbols only.");

    IResourceManagerContentPtr catalog(IID_ResourceManagerContent);
    if (!catalog)
        throw RequestError("resource_manager_unavailable", "Vectorworks did not provide the Resource Manager interface.");
    catalog->InitByTDType(static_cast<Sint16>(type));
    catalog->AddSymbolDefaultContent();

    if (operation == "search")
        return SearchResponse(*catalog, ReadText(request, "query", 256), type);
    if (operation == "download")
        return DownloadResponse(*catalog, ReadText(request, "name", 512), ReadText(request, "file_path", 4096), type);
    throw RequestError("invalid_request", "Unknown Resource Manager operation.");
}

json ErrorResponse(const char* code, const char* message)
{
    return {{"protocol", kProtocol}, {"ok", false}, {"error", code}, {"message", message}};
}

void HandleRequest()
{
    const char* rawPath = std::getenv("VWMCP_RESOURCE_REQUEST");
    if (rawPath == nullptr)
        return; // The menu item is inert unless the trusted MCP supplied a request.
    const fs::path requestPath(rawPath);
    const auto directory = requestPath.parent_path();
    if (!requestPath.is_absolute() || requestPath.filename() != "request.json" ||
        !IsOwnedPrivateEntry(directory, true) || !IsOwnedPrivateEntry(requestPath, false))
        return;
    const auto responsePath = directory / "response.json";
    const auto pendingResponse = directory / "response.pending";
    if (fs::exists(responsePath) || fs::exists(pendingResponse))
        return;

    json response;
    try {
        if (fs::file_size(requestPath) > kMaxRequestBytes)
            throw RequestError("invalid_request", "Resource Manager request is too large.");
        std::ifstream input(requestPath);
        response = Run(json::parse(input));
    } catch (const RequestError& error) {
        response = ErrorResponse(error.code, error.what());
    } catch (const json::exception&) {
        response = ErrorResponse("invalid_request", "Resource Manager request is not valid JSON.");
    } catch (const std::exception&) {
        response = ErrorResponse("resource_manager_error", "Vectorworks could not complete the Resource Manager request.");
    }

    std::ofstream output(pendingResponse);
    output << response.dump();
    output.close();
    if (output)
        fs::rename(pendingResponse, responsePath);
}

const SMenuDef kMenuDefinition = {
    EMenuEnableFlags{0}, EMenuEnableFlags{0},
    {"ResourceManager", "title"},
    {"ResourceManager", "category"},
    {"ResourceManager", "help"},
    31, 0, 0
};
} // namespace

class ResourceManagerSink : public VWMenu_EventSink {
public:
    explicit ResourceManagerSink(IVWUnknown* parent) : VWMenu_EventSink(parent) {}
    void DoInterface() override
    {
        try {
            HandleRequest();
        } catch (...) {
            // No C++ exception may cross a Vectorworks plug-in callback.
        }
    }
};

class ResourceManagerMenu : public VWExtensionMenu {
    DEFINE_VWMenuExtension;
public:
    explicit ResourceManagerMenu(CallBackPtr callback) : VWExtensionMenu(callback, kMenuDefinition, nullptr) {}
};

IMPLEMENT_VWMenuExtension(ResourceManagerMenu, ResourceManagerSink, "MCP Resource Manager", 1,
                          0x3f0b77ba, 0x46ea, 0x4bf4, 0xae, 0x52, 0x38, 0x27, 0x14, 0xa1, 0x22, 0xef);

const char* DefaultPluginVWRIdentifier() { return "VWMCPResourceManager"; }

extern "C" Sint32 GS_EXTERNAL_ENTRY plugin_module_ver() { return SDK_VERSION; }

extern "C" Sint32 GS_EXTERNAL_ENTRY plugin_module_main(Sint32 action, void* moduleInfo,
    const VWIID& iid, IVWUnknown*& interface, CallBackPtr callback)
{
    ::GS_InitializeVCOM(callback);
    Sint32 result = 0;
    REGISTER_Extension<ResourceManagerMenu>(GROUPID_ExtensionMenu, action, moduleInfo, iid, interface, callback, result);
    return result;
}
