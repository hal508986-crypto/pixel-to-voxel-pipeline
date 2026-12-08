@echo off
rem ============================================================
rem E2 宝箱 3 ランク イベント VFX (EnvFX) 目視確認ランチャー
rem   使い方: launch_envfx_e2_viewer.bat [1-6]   (引数なしでメニュー表示)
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
echo  ===== E2 宝箱イベント VFX 目視確認ビューワー =====
echo   1. 宝箱 3 ランク近接 [昼 / EnvFX ON / 輪郭付き / dGPU]
echo   2. 宝箱 3 ランク近接 [洞窟 --mood cave / EnvFX ON / 輪郭付き / dGPU]
echo   3. 宝箱 3 ランク近接 [スクリプト自動開閉デモ / 昼 / dGPU]
echo   4. 900 箱フィールド + 動作 4 箱 [EnvFX ON / dGPU]
echo   5. 宝箱 3 ランク近接 [昼 / iGPU quarter_viewer.exe]
echo   6. 宝箱 3 ランク近接 [洞窟 / iGPU quarter_viewer.exe]
echo   0. 終了
echo.
set /p "SEL=番号を選んでください [0-6]: "

:dispatch
if "%SEL%"=="0" goto :end
set "EXE="
set "SCENE="
set "OPTS="
set "NOTE="
if "%SEL%"=="1" set "EXE=quarter_viewer_dgpu.exe" & set "SCENE=chest_3ranks_close" & set "OPTS=--ortho 3.4 --cam-target 0,0.5,0 --scene-outline"
if "%SEL%"=="2" set "EXE=quarter_viewer_dgpu.exe" & set "SCENE=chest_3ranks_close" & set "OPTS=--mood cave --ortho 3.4 --cam-target 0,0.5,0 --scene-outline"
if "%SEL%"=="3" set "EXE=quarter_viewer_dgpu.exe" & set "SCENE=chest_3ranks_close" & set "OPTS=--ortho 3.4 --cam-target 0,0.5,0 --chest-script %SCN%\chest_open_close_seq.json"
if "%SEL%"=="4" set "EXE=quarter_viewer_dgpu.exe" & set "SCENE=chest_900" & set "OPTS=--ortho 40 --chest-script %SCN%\chest_900_active4.json"
if "%SEL%"=="5" set "EXE=quarter_viewer.exe" & set "SCENE=chest_3ranks_close" & set "OPTS=--ortho 3.4 --cam-target 0,0.5,0 --scene-outline"
if "%SEL%"=="6" set "EXE=quarter_viewer.exe" & set "SCENE=chest_3ranks_close" & set "OPTS=--mood cave --ortho 3.4 --cam-target 0,0.5,0 --scene-outline"
if "%SEL%"=="3" set "NOTE=[3] 起動直後に自動開閉スクリプトが 1 回だけ流れます。以降は O キーで開閉"
if "%SEL%"=="4" set "NOTE=[4] 起動直後に中央付近の 4 箱が 10 秒分開閉します。以降は O キーで全箱開閉"
if not defined EXE (
  echo [ERROR] 無効な番号です: %SEL%
  goto :fail
)

rem --- 実行ファイル確認 ---
if not exist "viewer\build\%EXE%" (
  echo [ERROR] viewer\build\%EXE% がありません。先に viewer\build.ps1 でビルドしてください。
  goto :fail
)

rem --- 宝箱 GLB・シーン・スクリプトが無ければ自動生成 ---
set "NEED_GEN="
if not exist "outputs\srpg_chests\glb\chest_wood_iron.glb" set "NEED_GEN=chest"
if not exist "outputs\srpg_chests\glb\chest_royal_gold.glb" set "NEED_GEN=chest"
if not exist "outputs\srpg_chests\glb\chest_obsidian_arcane.glb" set "NEED_GEN=chest"
if not exist "%SCN%\%SCENE%.scene" set "NEED_GEN=%NEED_GEN% scene"
if "%SEL%"=="3" if not exist "%SCN%\chest_open_close_seq.json" set "NEED_GEN=%NEED_GEN% scene"
if "%SEL%"=="4" if not exist "%SCN%\chest_900_active4.json" set "NEED_GEN=%NEED_GEN% scene"
if defined NEED_GEN goto :gen
goto :run

:gen
echo [INFO] E2 宝箱資産とシーンを生成します... [%NEED_GEN%]
if not exist "%PY%" (
  echo [ERROR] %PY% がありません。setup.ps1 で venv を整備してください。
  goto :fail
)
if not exist "outputs\srpg_chests\glb\chest_wood_iron.glb" goto :genchest
if not exist "outputs\srpg_chests\glb\chest_royal_gold.glb" goto :genchest
if not exist "outputs\srpg_chests\glb\chest_obsidian_arcane.glb" goto :genchest
goto :genscene
:genchest
"%PY%" scripts\build_interactive_chests.py --out outputs\srpg_chests
if errorlevel 1 (
  echo [ERROR] 宝箱 GLB の生成に失敗しました。
  goto :fail
)
:genscene
"%PY%" -c "import sys; sys.path.insert(0, 'scripts'); import run_envfx_e2_bench as b; b.build_scenes()"
if errorlevel 1 (
  echo [ERROR] シーン生成に失敗しました。
  goto :fail
)
if not exist "%SCN%\%SCENE%.scene" (
  echo [ERROR] %SCN%\%SCENE%.scene を生成できませんでした。
  goto :fail
)

:run
echo.
echo  ----- 操作キー -----
echo   O              : 宝箱の開閉 [連打・中断デモ]    X : EnvFX ON/OFF 切替 [画面左上に EnvFX: ON/OFF 表示]
echo   M              : 昼/洞窟ムード     E / Q : カメラ回転     WASD / 矢印 : 移動・パン
echo   マウス左ドラッグ : 視点操作          ホイール : ズーム      G : 影   D : DoF   U : FPS 上限解除
echo   F12 : スクリーンショット     ESC : 終了
if defined NOTE echo   %NOTE%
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
