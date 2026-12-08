@echo off
rem ============================================================
rem E1 発光鉱石・水晶 (EnvFX) 目視確認ランチャー
rem   使い方: launch_envfx_e1_viewer.bat [1-6]   (引数なしでメニュー表示)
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
echo  ===== E1 EnvFX 目視確認ビューワー =====
echo   1. E1 3資産ショーケース近接 [コバルト・琥珀・シアン水晶 / EnvFX ON / 輪郭付き / dGPU]
echo   2. 60x60 洞窟 + E1 発光鉱石・水晶 [--mood cave / EnvFX ON / dGPU]
echo   3. 鉱石 100 体配置クォータービュー [EnvFX ON / dGPU]
echo   4. 鉱石 900 体配置クォータービュー [EnvFX ON / dGPU]
echo   5. E1 3資産ショーケース近接 [iGPU quarter_viewer.exe]
echo   6. 60x60 洞窟 + E1 [iGPU quarter_viewer.exe]
echo   0. 終了
echo.
set /p "SEL=番号を選んでください [0-6]: "

:dispatch
if "%SEL%"=="0" goto :end
set "EXE="
set "SCENE="
set "OPTS="
if "%SEL%"=="1" set "EXE=quarter_viewer_dgpu.exe" & set "SCENE=showcase_close" & set "OPTS=--ortho 2.9 --cam-target 0,0.5,0 --scene-outline"
if "%SEL%"=="2" set "EXE=quarter_viewer_dgpu.exe" & set "SCENE=cave_60x60_envfx" & set "OPTS=--mood cave --ortho 5.5 --cam-target 30,2,12 --scene-outline"
if "%SEL%"=="3" set "EXE=quarter_viewer_dgpu.exe" & set "SCENE=ore_cobalt_100" & set "OPTS=--ortho 13"
if "%SEL%"=="4" set "EXE=quarter_viewer_dgpu.exe" & set "SCENE=ore_cobalt_900" & set "OPTS=--ortho 36"
if "%SEL%"=="5" set "EXE=quarter_viewer.exe" & set "SCENE=showcase_close" & set "OPTS=--ortho 2.9 --cam-target 0,0.5,0 --scene-outline"
if "%SEL%"=="6" set "EXE=quarter_viewer.exe" & set "SCENE=cave_60x60_envfx" & set "OPTS=--mood cave --ortho 5.5 --cam-target 30,2,12 --scene-outline"
if not defined EXE (
  echo [ERROR] 無効な番号です: %SEL%
  goto :fail
)

rem --- 実行ファイル確認 ---
if not exist "viewer\build\%EXE%" (
  echo [ERROR] viewer\build\%EXE% がありません。先に viewer\build.ps1 でビルドしてください。
  goto :fail
)

rem --- 資産・シーンが無ければ自動生成 ---
if not exist "outputs\envfx\fixtures\envfx_ore_cobalt.glb" goto :gen
if not exist "%SCN%\%SCENE%.scene" goto :gen
goto :run

:gen
echo [INFO] E1 フィクスチャ GLB とシーンを生成します...
if not exist "%PY%" (
  echo [ERROR] %PY% がありません。setup.ps1 で venv を整備してください。
  goto :fail
)
"%PY%" -c "import sys; sys.path.insert(0, 'scripts'); import run_envfx_e0_e1_bench as b; b.build_scenes()"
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
echo   E / Q          : カメラ回転        マウス左ドラッグ : 視点操作   ホイール : ズーム
echo   X              : EnvFX ON/OFF 切替 [画面左上に EnvFX: ON/OFF 表示]
echo   WASD / 矢印    : 移動・パン         P : カメラ切替   M : 昼/洞窟ムード   G : 影   D : DoF
echo   U : FPS 上限解除     F12 : スクリーンショット     ESC : 終了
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
