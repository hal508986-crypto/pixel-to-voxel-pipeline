@echo off
rem ============================================================
rem E3 マグマ [シームレス溶岩シェーダー] (EnvFX) 目視確認ランチャー
rem   使い方: launch_envfx_e3_viewer.bat [1-6]   (引数なしでメニュー表示)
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
echo  ===== E3 マグマ 目視確認ビューワー =====
echo   1. 60x60 洞窟・溶岩の橋 近接 [--mood cave / EnvFX ON / 輪郭付き / dGPU]
echo   2. 60x60 洞窟・溶岩の橋 遠景 [--mood cave / EnvFX ON / dGPU]
echo   3. マグマ 2x2 異回転シーム近接 [昼 / EnvFX ON / dGPU]
echo   4. マグマ 100 タイル クォータービュー [EnvFX ON / dGPU]
echo   5. マグマ 900 タイル 遠景クォータービュー [EnvFX ON / dGPU]
echo   6. 60x60 洞窟・溶岩の橋 近接 [--mood cave / EnvFX ON / iGPU quarter_viewer.exe]
echo   0. 終了
echo.
set /p "SEL=番号を選んでください [0-6]: "

:dispatch
if "%SEL%"=="0" goto :end
set "EXE="
set "SCENE="
set "OPTS="
if "%SEL%"=="1" set "EXE=quarter_viewer_dgpu.exe" & set "SCENE=cave_60x60_magma" & set "OPTS=--mood cave --ortho 6 --cam-target 42,1,30 --scene-outline"
if "%SEL%"=="2" set "EXE=quarter_viewer_dgpu.exe" & set "SCENE=cave_60x60_magma" & set "OPTS=--mood cave --ortho 20 --cam-target 42,1,30"
if "%SEL%"=="3" set "EXE=quarter_viewer_dgpu.exe" & set "SCENE=magma_seam_2x2" & set "OPTS=--ortho 2.5 --cam-target -0.5,-0.125,-0.5"
if "%SEL%"=="4" set "EXE=quarter_viewer_dgpu.exe" & set "SCENE=magma_100" & set "OPTS=--ortho 13"
if "%SEL%"=="5" set "EXE=quarter_viewer_dgpu.exe" & set "SCENE=magma_900" & set "OPTS=--ortho 36"
if "%SEL%"=="6" set "EXE=quarter_viewer.exe" & set "SCENE=cave_60x60_magma" & set "OPTS=--mood cave --ortho 6 --cam-target 42,1,30"
if not defined EXE (
  echo [ERROR] 無効な番号です: %SEL%
  goto :fail
)

rem --- 実行ファイル確認 ---
if not exist "viewer\build\%EXE%" (
  echo [ERROR] viewer\build\%EXE% がありません。先に viewer\build.ps1 でビルドしてください。
  goto :fail
)

rem --- マグマ GLB・シーンが無ければ自動生成 ---
if not exist "outputs\envfx\fixtures\envfx_magma_tile.glb" goto :gen
if not exist "%SCN%\%SCENE%.scene" goto :gen
goto :run

:gen
echo [INFO] E3 マグマ フィクスチャ GLB とシーンを生成します...
if not exist "%PY%" (
  echo [ERROR] %PY% がありません。setup.ps1 で venv を整備してください。
  goto :fail
)
"%PY%" -c "import sys; sys.path.insert(0, 'scripts'); import run_envfx_e3_bench as b; b.build_scenes()"
if errorlevel 1 (
  echo [ERROR] フィクスチャ/シーン生成に失敗しました。
  goto :fail
)
if not exist "%SCN%\%SCENE%.scene" (
  echo [ERROR] %SCN%\%SCENE%.scene を生成できませんでした。洞窟シーンは outputs\drpg_cave_60x60 が必要です。
  goto :fail
)

:run
echo.
echo  ----- 操作キー -----
echo   X : EnvFX ON/OFF 切替 [画面左上に EnvFX: ON/OFF 表示。溶岩の煮えたぎり脈動を比較]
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
