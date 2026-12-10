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

double GetProcessCpuSeconds()
{
    FILETIME created{}, exited{}, kernel{}, user{};
    if (!GetProcessTimes(GetCurrentProcess(), &created, &exited, &kernel, &user)) return 0.0;
    const auto toSeconds = [](const FILETIME& t) {
        return static_cast<double>((static_cast<unsigned long long>(t.dwHighDateTime) << 32) | t.dwLowDateTime) * 1.0e-7;
    };
    return toSeconds(kernel) + toSeconds(user);
}

void WaitGpuFinish()
{
    glFinish();
}

void SetViewerPolygonOffset(bool enable, float factor, float units)
{
    if (enable)
    {
        glEnable(GL_POLYGON_OFFSET_FILL);
        glPolygonOffset(factor, units);
    }
    else
    {
        glDisable(GL_POLYGON_OFFSET_FILL);
    }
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

int GetViewerGlInteger(unsigned int name)
{
    GLint value = 0;
    glGetIntegerv(name, &value);
    return static_cast<int>(value);
}

