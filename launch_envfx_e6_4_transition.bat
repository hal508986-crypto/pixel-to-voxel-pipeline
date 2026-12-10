@echo off
setlocal
cd /d "%~dp0"
set "OUT=outputs\envfx\e6\e6-4\transition-%RANDOM%"
if not exist ".venv\Scripts\python.exe" (
  echo .venv\Scripts\python.exe がありません。
  pause
  exit /b 1
)
if not exist "viewer\build\quarter_viewer.exe" (
  echo quarter_viewer.exe がありません。先に viewer\build.ps1 を実行してください。
  pause
  exit /b 1
)
call ".venv\Scripts\python.exe" "scripts\capture_e6_4_envfx.py" "%OUT%"
if errorlevel 1 exit /b %errorlevel%
call ".venv\Scripts\python.exe" "scripts\capture_e6_4_closeups.py" "%OUT%"
if errorlevel 1 exit /b %errorlevel%
start "" "%OUT%\composite_transition_8s.gif"
endlocal
