#include "sysinfo.h"
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <psapi.h>
#include <GL/gl.h>

double GetProcessWorkingSetMB()
{
    PROCESS_MEMORY_COUNTERS_EX pmc{};
    if (GetProcessMemoryInfo(GetCurrentProcess(), reinterpret_cast<PROCESS_MEMORY_COUNTERS*>(&pmc), sizeof(pmc)))
    {
        return static_cast<double>(pmc.WorkingSetSize) / (1024.0 * 1024.0);
    }
    return 0.0;
}

double GetProcessPrivateBytesMB()
{
    PROCESS_MEMORY_COUNTERS_EX pmc{};
    if (GetProcessMemoryInfo(GetCurrentProcess(), reinterpret_cast<PROCESS_MEMORY_COUNTERS*>(&pmc), sizeof(pmc)))
    {
        return static_cast<double>(pmc.PrivateUsage) / (1024.0 * 1024.0);
    }
    return 0.0;
}

void WaitGpuFinish()
{
    glFinish();
}

ViewerGlProc FindViewerGlProc(const char* name)
{
    const auto address = wglGetProcAddress(name);
    const auto value = reinterpret_cast<intptr_t>(address);
    if (value == 0 || value == 1 || value == 2 || value == 3 || value == -1) return nullptr;
    return address;
}

const char* GetViewerGlString(unsigned int name)
{
    const auto* value = glGetString(name);
    return value ? reinterpret_cast<const char*>(value) : "";
}

