@echo off
rem ============================================================
rem E4 川・湖・滝の水面 (EnvFX) 目視確認ランチャー
rem   使い方: launch_envfx_e4_viewer.bat [1-6]   (引数なしでメニュー表示)
rem ============================================================
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"

set "PY=.venv\Scripts\python.exe"
set "SCN=outputs\envfx\scenes"
set "SEL=%~1"

if not defined SEL goto :menu
goto :dispatch

:menu
echo.
echo  ===== E4 水面 目視確認ビューワー =====
echo   1. 固定接続シーン [全形状・回転・符号変種・滝・湖] 近接 [昼 / EnvFX ON / 輪郭付き / dGPU]
echo   2. 30x30 実マップ field_30x30_envfx quarter-view [昼 / EnvFX ON / dGPU]
echo   3. 滝＋飛沫 近接 [昼 / EnvFX ON / dGPU]
echo   4. 固定接続シーン 洞窟 [--mood cave / EnvFX ON / dGPU]
echo   5. 湖面 900 配置 遠景 [EnvFX ON / dGPU]
echo   6. 30x30 実マップ [EnvFX ON / iGPU quarter_viewer.exe]
echo   0. 終了
echo.
set /p "SEL=番号を選んでください [0-6]: "

:dispatch
if "%SEL%"=="0" goto :end
set "EXE="
set "SCENE="
set "OPTS="
if "%SEL%"=="1" set "EXE=quarter_viewer_dgpu.exe" & set "SCENE=water_connections" & set "OPTS=--ortho 12 --cam-target 0,0,0 --scene-outline"
if "%SEL%"=="2" set "EXE=quarter_viewer_dgpu.exe" & set "SCENE=field_30x30_envfx" & set "OPTS=--ortho 7 --cam-target 24,0.2,14"
if "%SEL%"=="3" set "EXE=quarter_viewer_dgpu.exe" & set "SCENE=waterfall_close" & set "OPTS=--ortho 3 --cam-target -6,0,12"
if "%SEL%"=="4" set "EXE=quarter_viewer_dgpu.exe" & set "SCENE=water_connections" & set "OPTS=--mood cave --ortho 12 --cam-target 0,0,0"
if "%SEL%"=="5" set "EXE=quarter_viewer_dgpu.exe" & set "SCENE=water_900" & set "OPTS=--ortho 36"
if "%SEL%"=="6" set "EXE=quarter_viewer.exe" & set "SCENE=field_30x30_envfx" & set "OPTS=--ortho 7 --cam-target 24,0.2,14"
if not defined EXE (
  echo [ERROR] 無効な番号です: %SEL%
  goto :fail
)

rem --- 実行ファイル確認 ---
if not exist "viewer\build\%EXE%" (
  echo [ERROR] viewer\build\%EXE% がありません。先に viewer\build.ps1 でビルドしてください。
  goto :fail
)

rem --- 水面 GLB・シーンが無ければ自動生成 ---
if not exist "outputs\envfx\fixtures\envfx_river_waterfall.glb" goto :gen
if not exist "%SCN%\%SCENE%.scene" goto :gen
goto :run

:gen
echo [INFO] E4 水面フィクスチャ GLB とシーンを生成します...
if not exist "%PY%" (
  echo [ERROR] %PY% がありません。setup.ps1 で venv を整備してください。
  goto :fail
)
"%PY%" -c "import sys; sys.path.insert(0, 'scripts'); import run_envfx_e4_bench as b; b.build_water_fixtures(); b.build_scenes(); b.build_field_scene(b.OUTPUT / 'scenes')"
if errorlevel 1 (
  echo [ERROR] フィクスチャ/シーン生成に失敗しました。
  goto :fail
)
if not exist "%SCN%\%SCENE%.scene" (
  echo [ERROR] %SCN%\%SCENE%.scene を生成できませんでした。
  goto :fail
)

:run
echo.
echo  ----- 操作キー -----
echo   X : EnvFX ON/OFF 切替 [画面左上に EnvFX: ON/OFF 表示。水面の流れ・岸の泡・滝を比較]
echo   M : 昼/洞窟ムード     E / Q : カメラ回転     WASD / 矢印 : 移動・パン
echo   マウス左ドラッグ : 視点操作     ホイール : ズーム     G : 影   D : DoF   U : FPS 上限解除
echo   F12 : スクリーンショット     ESC : 終了
echo  --------------------
echo  起動: %EXE%  シーン: %SCENE%
echo.
"viewer\build\%EXE%" --root "%CD%" --scene "%SCN%\%SCENE%.scene" --envfx 1 %OPTS%
goto :end

:fail
echo.
pause
exit /b 1

:end
endlocal
exit /b 0
