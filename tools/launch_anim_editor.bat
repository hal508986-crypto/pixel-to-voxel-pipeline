@echo off
cd /d "%~dp0\.."
.\.venv\Scripts\python.exe scripts\patch_glb_animations.py --serve --port 8765
pause
