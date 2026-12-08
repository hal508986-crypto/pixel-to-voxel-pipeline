#pragma once
#include <string>

// Opens a native Windows Open File dialog for .glb files.
// Returns UTF-8 path, or empty string if cancelled.
std::string OpenGlbFileDialogUtf8(const std::string& initialDirUtf8 = "");

// Returns the directory containing the running .exe as UTF-8 (Unicode-safe via GetModuleFileNameW).
std::string GetExeDirUtf8();

// Converts a Windows wide path into a path string safe for raylib's ANSI fopen()
// (uses 8.3 short path fallback if needed, then CP_ACP).
std::string WidePathToRaylibPath(const std::wstring& widePath);
