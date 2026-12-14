#pragma once

#include <string>
#include <vector>

namespace studio {

std::vector<std::string> GetCommandLineArgsUtf8();

std::wstring Utf8ToWide(const std::string& utf8);
std::string WideToUtf8(const std::wstring& wide);

// Converts a wide filesystem path (including Japanese/Unicode characters) into an ANSI or 8.3 short path
// suitable for raylib's C-string file loaders (LoadModel, LoadModelAnimations, ExportImage).
std::string WidePathToRaylibPath(const std::wstring& widePath);
std::string Utf8PathToRaylibPath(const std::string& utf8Path);

// Modern Windows folder picker (COM IFileOpenDialog + FOS_PICKFOLDERS).
std::string PickFolderDialogUtf8(const std::string& initialDirUtf8 = "");

// Windows file dialog for a single .glb file.
std::string OpenGlbFileDialogUtf8(const std::string& initialDirUtf8 = "");

std::string GetExeDirUtf8();
std::string GetLastDirFilePathUtf8();
std::string LoadLastDirUtf8();
bool SaveLastDirUtf8(const std::string& dirUtf8);

bool IsDirectoryUtf8(const std::string& pathUtf8);
bool FileExistsUtf8(const std::string& pathUtf8);
bool EnsureDirUtf8(const std::string& dirUtf8);

} // namespace studio
