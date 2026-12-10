"""計測時の表示の状態を記録する（無人・モニター電源オフの環境で、ゲート 3 が代理指標になるかを後から判断するため）。

デスクトップのモード（幅・高さ・Hz）、モニター数、前面ウィンドウ、無入力時間を Win32 から取る（Windows 以外・失敗時は None を入れる）。
"""

import ctypes
import sys
import time
from ctypes import wintypes


class _DevMode(ctypes.Structure):
    _fields_ = [("dmDeviceName", ctypes.c_wchar * 32), ("dmSpecVersion", wintypes.WORD), ("dmDriverVersion", wintypes.WORD),
                ("dmSize", wintypes.WORD), ("dmDriverExtra", wintypes.WORD), ("dmFields", wintypes.DWORD),
                ("dmPositionX", ctypes.c_long), ("dmPositionY", ctypes.c_long), ("dmDisplayOrientation", wintypes.DWORD),
                ("dmDisplayFixedOutput", wintypes.DWORD), ("dmColor", ctypes.c_short), ("dmDuplex", ctypes.c_short),
                ("dmYResolution", ctypes.c_short), ("dmTTOption", ctypes.c_short), ("dmCollate", ctypes.c_short),
                ("dmFormName", ctypes.c_wchar * 32), ("dmLogPixels", wintypes.WORD), ("dmBitsPerPel", wintypes.DWORD),
                ("dmPelsWidth", wintypes.DWORD), ("dmPelsHeight", wintypes.DWORD), ("dmDisplayFlags", wintypes.DWORD),
                ("dmDisplayFrequency", wintypes.DWORD), ("dmICMMethod", wintypes.DWORD), ("dmICMIntent", wintypes.DWORD),
                ("dmMediaType", wintypes.DWORD), ("dmDitherType", wintypes.DWORD), ("dmReserved1", wintypes.DWORD),
                ("dmReserved2", wintypes.DWORD), ("dmPanningWidth", wintypes.DWORD), ("dmPanningHeight", wintypes.DWORD)]


class _LastInput(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


KEYS = ("display_width", "display_height", "display_hz", "monitor_count", "foreground_title", "foreground_minimized",
        "idle_seconds", "timestamp")


def capture():
    """表示の状態の辞書。取れない項目は None。"""
    state = dict.fromkeys(KEYS)
    state["timestamp"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    if sys.platform != "win32":
        return state
    try:
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        mode = _DevMode()
        mode.dmSize = ctypes.sizeof(_DevMode)
        if user32.EnumDisplaySettingsW(None, -1, ctypes.byref(mode)):   # ENUM_CURRENT_SETTINGS
            state.update(display_width=int(mode.dmPelsWidth), display_height=int(mode.dmPelsHeight), display_hz=int(mode.dmDisplayFrequency))
        state["monitor_count"] = int(user32.GetSystemMetrics(80))        # SM_CMONITORS
        hwnd = user32.GetForegroundWindow()
        if hwnd:
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            state["foreground_title"] = buf.value
            state["foreground_minimized"] = bool(user32.IsIconic(hwnd))
        info = _LastInput()
        info.cbSize = ctypes.sizeof(_LastInput)
        if user32.GetLastInputInfo(ctypes.byref(info)):
            kernel32.GetTickCount.restype = wintypes.DWORD
            state["idle_seconds"] = ((kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000.0
    except (OSError, AttributeError):
        pass
    return state
