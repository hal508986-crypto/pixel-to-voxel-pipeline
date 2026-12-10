@echo off
setlocal
cd /d "%~dp0"
"viewer\build\quarter_viewer.exe" --scene "outputs\envfx\e6\e6-3\review-final\cave_fog_on.scene" --envfx 1 --envfx-time 0.91 --wind-speed 0 --wind-yaw 0 --ortho 12 --cam-target 9,0.8,15 --cam-yaw 35 --cam-pitch 38 --dof 0 --haze
endlocal
