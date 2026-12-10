@echo off
rem ============================================================
rem E5b-1 風のインスタンス属性化 目視確認ランチャー  [iGPU: quarter_viewer.exe]
rem   使い方: launch_envfx_e5b1_viewer.bat [1-7]   (引数なしでメニュー表示)
rem   --wind-impl w1^|w2^|w3^|w4   風の方式。w1=E5a 頂点ごと / w2=変位なし / w3=インスタンス定数の近似 / w4=今回の実装（既定）
rem   実行中は F3 でフレーム時間グラフ。製品設定 = in-flight cap 2 + 60 fps 上限 + 固定時間刻み + 描画補間
rem   w1 と w4 は見た目がほぼ同じ [数ピクセルの丸め差のみ]。w3 は木ごとの風が同じ強さで揺れる。w2 は木が揺れない。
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
echo  ===== E5b-1 風のインスタンス属性化 目視確認ビューワー [iGPU] =====
echo   1. 60x60 実マップ [ortho 23 / w4 = 今回の実装 / 製品設定]
echo   2. 同じマップ [ortho 23 / w1 = E5a の頂点ごと。1 との見た目比較用]
echo   3. 同じマップ [ortho 23 / w2 = 変位なし。固定費の確認]
echo   4. 同じマップ [ortho 23 / w3 = インスタンス定数の近似]
echo   5. 複合シーン [ortho 16 / w4]
echo   6. 木のクローズアップ [ortho 4.4 / w4 / 影と輪郭あり。根元が浮かないことの確認]
echo   7. 木のクローズアップ [ortho 4.4 / w1。6 との見た目比較用]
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
if "%SEL%"=="1" set "SCENE=field_60x60_envfx_e5b0" & set "OPTS=--ortho 23 --cam-target 29.5,0.7,29.5 --wind-impl w4 %COMMON%"
if "%SEL%"=="2" set "SCENE=field_60x60_envfx_e5b0" & set "OPTS=--ortho 23 --cam-target 29.5,0.7,29.5 --wind-impl w1 %COMMON%"
if "%SEL%"=="3" set "SCENE=field_60x60_envfx_e5b0" & set "OPTS=--ortho 23 --cam-target 29.5,0.7,29.5 --wind-impl w2 %COMMON%"
if "%SEL%"=="4" set "SCENE=field_60x60_envfx_e5b0" & set "OPTS=--ortho 23 --cam-target 29.5,0.7,29.5 --wind-impl w3 %COMMON%"
if "%SEL%"=="5" set "SCENE=combo_envfx_e5b0" & set "OPTS=--ortho 16 --cam-target 20,0.7,17 --wind-impl w4 %COMMON%"
if "%SEL%"=="6" set "SCENE=foliage_close_e5a" & set "OPTS=--ortho 4.4 --cam-target 0.8,0.85,0.95 --cam-yaw 35 --cam-pitch 30 --shadow --scene-outline --wind-speed 8 --wind-impl w4"
if "%SEL%"=="7" set "SCENE=foliage_close_e5a" & set "OPTS=--ortho 4.4 --cam-target 0.8,0.85,0.95 --cam-yaw 35 --cam-pitch 30 --shadow --scene-outline --wind-speed 8 --wind-impl w1"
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
if not exist "%DIR%\%SCENE%.scene" (
  echo [ERROR] %DIR%\%SCENE%.scene を生成できませんでした。
  goto :fail
)

:run
echo.
echo  ----- 操作キー -----
echo   F3 : フレーム時間グラフ     U : FPS 上限の解除/復帰     N : 輪郭モード切替     G : 影の ON/OFF
echo   Q / E : カメラ回転     マウス左ドラッグ : 視点     ホイール : ズーム     R : 視点リセット
echo   F12 : スクリーンショット     ESC : 終了
echo  --------------------
echo   確認ポイント: 1 と 2 [6 と 7] で木の揺れ・影・輪郭が同じ。3 は揺れない。4 は木ごとの揺れ方の差が消える。
echo                 根元が地面から離れない。強風でも樹冠の付け根に穴が出ない。遠景で揺れが連続している。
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
