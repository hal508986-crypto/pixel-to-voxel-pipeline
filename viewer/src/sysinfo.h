#pragma once
#include <cstdint>

double GetProcessWorkingSetMB();
double GetProcessPrivateBytesMB();
double GetProcessCpuSeconds(); // このプロセスの CPU 時間（カーネル+ユーザー、全スレッド合計。秒）
void WaitGpuFinish();
void SetViewerPolygonOffset(bool enable, float factor, float units); // 輪郭マスクの深度一致（別プログラムの深度との比較）用。GL_POLYGON_OFFSET_FILL
using ViewerGlProc = intptr_t (__stdcall*)();
ViewerGlProc FindViewerGlProc(const char* name);
const char* GetViewerGlString(unsigned int name);

