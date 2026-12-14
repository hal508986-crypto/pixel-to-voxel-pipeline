#include "win_platform.h"

#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <commdlg.h>
#include <shellapi.h>
#include <shobjidl.h>
#include <shlobj.h>

#include <filesystem>
#include <fstream>
#include <sstream>

namespace fs = std::filesystem;

namespace studio {

std::vector<std::string> GetCommandLineArgsUtf8()
{
    std::vector<std::string> args;
    int argc = 0;
    LPWSTR* argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (!argv) return args;
    args.reserve(static_cast<size_t>(argc));
    for (int i = 0; i < argc; ++i)
    {
        args.push_back(WideToUtf8(std::wstring(argv[i])));
    }
    LocalFree(argv);
    return args;
}

std::wstring Utf8ToWide(const std::string& utf8)
{
    if (utf8.empty()) return {};
    int n = MultiByteToWideChar(CP_UTF8, 0, utf8.data(), static_cast<int>(utf8.size()), nullptr, 0);
    if (n <= 0) return {};
    std::wstring wide(static_cast<size_t>(n), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, utf8.data(), static_cast<int>(utf8.size()), wide.data(), n);
    return wide;
}

std::string WideToUtf8(const std::wstring& wide)
{
    if (wide.empty()) return {};
    int n = WideCharToMultiByte(CP_UTF8, 0, wide.data(), static_cast<int>(wide.size()), nullptr, 0, nullptr, nullptr);
    if (n <= 0) return {};
    std::string utf8(static_cast<size_t>(n), '\0');
    WideCharToMultiByte(CP_UTF8, 0, wide.data(), static_cast<int>(wide.size()), utf8.data(), n, nullptr, nullptr);
    return utf8;
}

std::string WidePathToRaylibPath(const std::wstring& widePath)
{
    if (widePath.empty()) return {};
    BOOL usedDef = FALSE;
    int n = WideCharToMultiByte(CP_ACP, 0, widePath.c_str(), static_cast<int>(widePath.size()), nullptr, 0, nullptr, &usedDef);
    if (n > 0 && !usedDef)
    {
        std::string out(static_cast<size_t>(n), '\0');
        WideCharToMultiByte(CP_ACP, 0, widePath.c_str(), static_cast<int>(widePath.size()), out.data(), n, nullptr, nullptr);
        return out;
    }
    wchar_t shortBuf[4096] = { 0 };
    DWORD sn = GetShortPathNameW(widePath.c_str(), shortBuf, static_cast<DWORD>(sizeof(shortBuf) / sizeof(shortBuf[0])));
    std::wstring src = (sn > 0 && sn < 4096) ? std::wstring(shortBuf, sn) : widePath;
    int n2 = WideCharToMultiByte(CP_ACP, 0, src.c_str(), static_cast<int>(src.size()), nullptr, 0, nullptr, nullptr);
    if (n2 <= 0) return {};
    std::string out(static_cast<size_t>(n2), '\0');
    WideCharToMultiByte(CP_ACP, 0, src.c_str(), static_cast<int>(src.size()), out.data(), n2, nullptr, nullptr);
    return out;
}

std::string Utf8PathToRaylibPath(const std::string& utf8Path)
{
    if (utf8Path.empty()) return {};
    std::wstring w = Utf8ToWide(utf8Path);
    if (w.empty()) return utf8Path;
    std::string res = WidePathToRaylibPath(w);
    return res.empty() ? utf8Path : res;
}

std::string PickFolderDialogUtf8(const std::string& initialDirUtf8)
{
    HRESULT initHr = CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE);
    const bool needUninit = SUCCEEDED(initHr);
    if (FAILED(initHr) && initHr != RPC_E_CHANGED_MODE)
    {
        return {};
    }

    std::string selected;
    IFileOpenDialog* dlg = nullptr;
    HRESULT hr = CoCreateInstance(CLSID_FileOpenDialog, nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&dlg));
    if (SUCCEEDED(hr) && dlg != nullptr)
    {
        DWORD opts = 0;
        if (SUCCEEDED(dlg->GetOptions(&opts)))
        {
            dlg->SetOptions(opts | FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM | FOS_PATHMUSTEXIST);
        }
        dlg->SetTitle(L"Select Voxel Asset Folder");

        if (!initialDirUtf8.empty())
        {
            std::wstring wInit = Utf8ToWide(initialDirUtf8);
            if (!wInit.empty())
            {
                IShellItem* initItem = nullptr;
                if (SUCCEEDED(SHCreateItemFromParsingName(wInit.c_str(), nullptr, IID_PPV_ARGS(&initItem))) && initItem)
                {
                    dlg->SetFolder(initItem);
                    initItem->Release();
                }
            }
        }

        HWND owner = GetActiveWindow();
        if (SUCCEEDED(dlg->Show(owner)))
        {
            IShellItem* item = nullptr;
            if (SUCCEEDED(dlg->GetResult(&item)) && item != nullptr)
            {
                PWSTR pathW = nullptr;
                if (SUCCEEDED(item->GetDisplayName(SIGDN_FILESYSPATH, &pathW)) && pathW != nullptr)
                {
                    selected = WideToUtf8(std::wstring(pathW));
                    CoTaskMemFree(pathW);
                }
                item->Release();
            }
        }
        dlg->Release();
    }

    if (needUninit) CoUninitialize();
    return selected;
}

std::string OpenGlbFileDialogUtf8(const std::string& initialDirUtf8)
{
    wchar_t fileBuf[4096] = { 0 };
    std::wstring initDir = Utf8ToWide(initialDirUtf8);

    OPENFILENAMEW ofn{};
    ofn.lStructSize = sizeof(ofn);
    ofn.hwndOwner = GetActiveWindow();
    ofn.lpstrFilter = L"glTF Binary (*.glb)\0*.glb\0All Files (*.*)\0*.*\0";
    ofn.lpstrFile = fileBuf;
    ofn.nMaxFile = static_cast<DWORD>(sizeof(fileBuf) / sizeof(fileBuf[0]));
    ofn.lpstrInitialDir = initDir.empty() ? nullptr : initDir.c_str();
    ofn.lpstrTitle = L"Open Voxel GLB Asset";
    ofn.Flags = OFN_PATHMUSTEXIST | OFN_FILEMUSTEXIST | OFN_NOCHANGEDIR;

    if (GetOpenFileNameW(&ofn))
    {
        return WideToUtf8(std::wstring(fileBuf));
    }
    return {};
}

std::string GetExeDirUtf8()
{
    wchar_t buf[4096] = { 0 };
    DWORD len = GetModuleFileNameW(nullptr, buf, static_cast<DWORD>(sizeof(buf) / sizeof(buf[0])));
    if (len == 0) return {};
    std::wstring full(buf, len);
    size_t pos = full.find_last_of(L"\\/");
    if (pos != std::wstring::npos) full.resize(pos);
    return WideToUtf8(full);
}

std::string GetLastDirFilePathUtf8()
{
    PWSTR localAppData = nullptr;
    std::wstring base;
    if (SUCCEEDED(SHGetKnownFolderPath(FOLDERID_LocalAppData, 0, nullptr, &localAppData)) && localAppData != nullptr)
    {
        base = localAppData;
        CoTaskMemFree(localAppData);
    }
    else
    {
        wchar_t envBuf[4096] = { 0 };
        DWORD n = GetEnvironmentVariableW(L"LOCALAPPDATA", envBuf, 4096);
        if (n > 0 && n < 4096) base.assign(envBuf, n);
    }
    if (base.empty()) return {};
    fs::path p = fs::path(base) / L"VoxelStudioViewer" / L"last_dir.txt";
    return WideToUtf8(p.wstring());
}

std::string LoadLastDirUtf8()
{
    std::string cfg = GetLastDirFilePathUtf8();
    if (cfg.empty()) return {};
    fs::path cfgPath(Utf8ToWide(cfg));
    std::error_code ec;
    if (!fs::exists(cfgPath, ec)) return {};
    std::ifstream ifs(cfgPath, std::ios::binary);
    if (!ifs) return {};
    std::ostringstream oss;
    oss << ifs.rdbuf();
    std::string s = oss.str();
    while (!s.empty() && (s.back() == '\r' || s.back() == '\n' || s.back() == ' ' || s.back() == '\t'))
    {
        s.pop_back();
    }
    if (s.empty()) return {};
    if (!IsDirectoryUtf8(s)) return {};
    return s;
}

bool SaveLastDirUtf8(const std::string& dirUtf8)
{
    if (dirUtf8.empty()) return false;
    std::string cfg = GetLastDirFilePathUtf8();
    if (cfg.empty()) return false;
    fs::path cfgPath(Utf8ToWide(cfg));
    std::error_code ec;
    fs::create_directories(cfgPath.parent_path(), ec);
    if (ec) return false;
    std::ofstream ofs(cfgPath, std::ios::binary | std::ios::trunc);
    if (!ofs) return false;
    ofs << dirUtf8 << "\n";
    return ofs.good();
}

bool IsDirectoryUtf8(const std::string& pathUtf8)
{
    if (pathUtf8.empty()) return false;
    std::error_code ec;
    return fs::is_directory(fs::path(Utf8ToWide(pathUtf8)), ec);
}

bool FileExistsUtf8(const std::string& pathUtf8)
{
    if (pathUtf8.empty()) return false;
    std::error_code ec;
    return fs::is_regular_file(fs::path(Utf8ToWide(pathUtf8)), ec);
}

bool EnsureDirUtf8(const std::string& dirUtf8)
{
    if (dirUtf8.empty()) return true;
    std::error_code ec;
    fs::create_directories(fs::path(Utf8ToWide(dirUtf8)), ec);
    return !ec;
}

} // namespace studio
