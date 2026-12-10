@echo off
rem ============================================================
rem E5b-S 影の最適化 目視確認ランチャー  [iGPU: quarter_viewer.exe]
rem   使い方: launch_envfx_e5bs_viewer.bat [1-7]   (引数なしでメニュー表示)
rem   --shadow-opt all^|none   画質を変えない影の最適化（画面に影が届かない物を影パスから外す）。既定は all。画は none と同じ
rem   --shadow-size N          影の解像度（画質を変える案。既定 2048。比較用）
rem   実行中は G キーで影の ON/OFF、F3 でフレーム時間グラフ。製品設定 = in-flight cap 2 + 60 fps 上限 + 固定時間刻み + 描画補間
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
echo  ===== E5b-S 影の最適化 目視確認ビューワー [iGPU] =====
echo   1. ユニットシーン [60x60 実マップ + 味方・敵 12 体 + 宝箱 3 個 / ortho 16 / 製品設定]
echo   2. 同じシーン [ortho 23 / 製品設定。3 本立てゲートの対象]
echo   3. 同じシーン [ortho 7 / 影の範囲が画角より広い。最適化の効果が最も出る]
echo   4. 同じシーンで影の最適化なし [--shadow-opt none。1 や 3 と見た目が同じことの確認]
echo   5. 影の解像度 1024 [--shadow-size 1024。画質を変える案。ortho 16]
echo   6. 影の解像度 1536 [--shadow-size 1536。画質を変える案。ortho 16]
echo   7. 60x60 実マップ [ortho 23 / 製品設定。ユニットなしの基準]
echo   0. 終了
echo.
set /p "SEL=番号を選んでください [0-7]: "

:dispatch
if "%SEL%"=="0" goto :end
set "EXE=quarter_viewer.exe"
set "SCENE="
set "DIR=%SCN%"
set "OPTS="
set "COMMON=--wind-speed 4 --envfx-quality medium --pacing product --outline-mode targets --pace-graph"
if "%SEL%"=="1" set "SCENE=units_60x60_e5bs" & set "OPTS=--ortho 16 --cam-target 22,0.7,26 %COMMON%"
if "%SEL%"=="2" set "SCENE=units_60x60_e5bs" & set "OPTS=--ortho 23 --cam-target 22,0.7,26 %COMMON%"
if "%SEL%"=="3" set "SCENE=units_60x60_e5bs" & set "OPTS=--ortho 7 --cam-target 22,0.7,26 %COMMON%"
if "%SEL%"=="4" set "SCENE=units_60x60_e5bs" & set "OPTS=--ortho 7 --cam-target 22,0.7,26 --shadow-opt none %COMMON%"
if "%SEL%"=="5" set "SCENE=units_60x60_e5bs" & set "OPTS=--ortho 16 --cam-target 22,0.7,26 --shadow-size 1024 %COMMON%"
if "%SEL%"=="6" set "SCENE=units_60x60_e5bs" & set "OPTS=--ortho 16 --cam-target 22,0.7,26 --shadow-size 1536 %COMMON%"
if "%SEL%"=="7" set "SCENE=field_60x60_envfx_e5b0" & set "OPTS=--ortho 23 --cam-target 29.5,0.7,29.5 %COMMON%"
if not defined SCENE (
  echo [ERROR] 無効な番号です: %SEL%
  goto :fail
)

rem --- 実行ファイル確認 ---
if not exist "viewer\build\%EXE%" (
  echo [ERROR] viewer\build\%EXE% がありません。先に viewer\build.ps1 でビルドしてください。
  goto :fail
)

rem --- シーンが無ければ自動生成 ---
if not exist "%DIR%\%SCENE%.scene" goto :gen
goto :run

:gen
echo [INFO] シーンを生成します...
if not exist "%PY%" (
  echo [ERROR] %PY% がありません。setup.ps1 で venv を整備してください。
  goto :fail
)
if not exist "outputs\envfx\foliage_glb\envfx_tree_sakura.glb" "%PY%" scripts\build_envfx_foliage_fixtures.py
"%PY%" scripts\run_envfx_e5b0_bench.py scenes
"%PY%" scripts\run_envfx_e5bs_bench.py scenes
if not exist "%DIR%\%SCENE%.scene" (
  echo [ERROR] %DIR%\%SCENE%.scene を生成できませんでした。
  goto :fail
)

:run
echo.
echo  ----- 操作キー -----
echo   G  : 影の ON/OFF     N : 輪郭モード切替     F3 : フレーム時間グラフ     U : FPS 上限の解除/復帰
echo   WASD / 矢印 : ヒーロー移動 [Shift でダッシュ]     Q / E : カメラ回転     マウス左ドラッグ : 視点
echo   ホイール : ズーム     Tab : ヒーロー切替     O : 宝箱     Space : 攻撃     R : 視点リセット
echo   F12 : スクリーンショット     ESC : 終了
echo  --------------------
echo   確認ポイント: 1 / 3 と 4 で影の見た目が同じ [最適化は画質を変えない]。5 / 6 は影の縁が粗くなる [画質を変える案]。
echo                 ズームイン [3] で影が欠けない。画面の外から影が伸びてくる木・建物の影が出る。
echo  起動: %EXE%  シーン: %SCENE%
echo.
"viewer\build\%EXE%" --root "%CD%" --scene "%DIR%\%SCENE%.scene" --envfx 1 %OPTS%
goto :end

:fail
echo.
pause
exit /b 1

:end
endlocal
exit /b 0
