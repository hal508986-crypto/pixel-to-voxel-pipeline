@echo off
setlocal
cd /d "%~dp0"
viewer\build\quarter_viewer.exe --root "%CD%" --scene "outputs\envfx\e6\e6-1\harbor-town\harbor_town_v3_rain.scene" --envfx 1 --cam-target 11,0.7,9 --ortho 26 --cam-yaw 45 --cam-pitch 35.264 --outline-mode targets
endlocal
