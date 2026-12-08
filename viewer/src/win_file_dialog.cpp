#include "win_file_dialog.h"

#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <commdlg.h>
#include <vector>

static std::wstring Utf8ToWide(const std::string& s)
{
    if (s.empty()) return {};
    int n = MultiByteToWideChar(CP_UTF8, 0, s.c_str(), static_cast<int>(s.size()), nullptr, 0);
    if (n <= 0) return {};
    std::wstring w(static_cast<size_t>(n), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, s.c_str(), static_cast<int>(s.size()), w.data(), n);
    return w;
}

static std::string WideToUtf8(const std::wstring& w)
{
    if (w.empty()) return {};
    int n = WideCharToMultiByte(CP_UTF8, 0, w.c_str(), static_cast<int>(w.size()), nullptr, 0, nullptr, nullptr);
    if (n <= 0) return {};
    std::string s(static_cast<size_t>(n), '\0');
    WideCharToMultiByte(CP_UTF8, 0, w.c_str(), static_cast<int>(w.size()), s.data(), n, nullptr, nullptr);
    return s;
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
    ofn.lpstrTitle = L"Open Voxel GLB Model or VFX";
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

std::string WidePathToRaylibPath(const std::wstring& widePath)
{
    if (widePath.empty()) return {};
    // Try Windows native ACP first; if any character cannot be represented losslessly, use 8.3 short path.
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
