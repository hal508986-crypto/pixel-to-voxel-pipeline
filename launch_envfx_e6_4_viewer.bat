@echo off
setlocal
cd /d "%~dp0"
if not exist "viewer\build\quarter_viewer.exe" (
  echo quarter_viewer.exe がありません。先に viewer\build.ps1 を実行してください。
  pause
  exit /b 1
)
"viewer\build\quarter_viewer.exe" --scene "outputs\envfx\e6\e6-4\built-final5\scenes\field30.scene" --envfx 1 --haze --dof 2 --ortho 16 --cam-target 14.5,0.8,14.5
endlocal
