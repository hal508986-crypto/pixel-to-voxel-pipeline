#pragma once
#include <cstdint>

double GetProcessWorkingSetMB();
double GetProcessPrivateBytesMB();
double GetProcessCpuSeconds(); // このプロセスの CPU 時間（カーネル+ユーザー、全スレッド合計。秒）
void WaitGpuFinish();
using ViewerGlProc = intptr_t (__stdcall*)();
ViewerGlProc FindViewerGlProc(const char* name);
const char* GetViewerGlString(unsigned int name);

