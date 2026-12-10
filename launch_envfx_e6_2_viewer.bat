@echo off
setlocal
cd /d "%~dp0"
"viewer\build\quarter_viewer.exe" --scene "outputs\envfx\e6\e6-2\review-v2\transition.scene" --envfx 1 --dof 0 --haze
endlocal
