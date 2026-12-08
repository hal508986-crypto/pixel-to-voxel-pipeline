#pragma once
#include <cstdint>

double GetProcessWorkingSetMB();
double GetProcessPrivateBytesMB();
void WaitGpuFinish();
using ViewerGlProc = intptr_t (__stdcall*)();
ViewerGlProc FindViewerGlProc(const char* name);
const char* GetViewerGlString(unsigned int name);

