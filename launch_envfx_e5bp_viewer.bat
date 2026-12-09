@echo off
rem ============================================================
rem E5b-P 製品の描画ループ（フレームペーシング）目視確認ランチャー  [iGPU: quarter_viewer.exe]
rem   使い方: launch_envfx_e5bp_viewer.bat [1-4]   (引数なしでメニュー表示)
rem   製品設定 = in-flight cap 2 + 60 fps 上限 + 固定時間刻み(1/60 s)のシミュレーション + 描画補間
rem   比較用   = --pacing legacy （旧既定: 60fps・fence なし・可変 dt）  --pacing uncapped （上限なし・fence なし）
rem   旧挙動を完全に再現するなら --pacing legacy --warmup-frames 0 （legacy でも既定ではウォームアップ 12 フレームが走る）
rem   個別指定 = --max-inflight 0..3   --fps-cap N   --fence-pos after^|before   --fence-wait block^|spin^|poll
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
echo  ===== E5b-P フレームペーシング 目視確認ビューワー [iGPU] =====
echo   1. 60x60 実マップ [ortho 23 / 通常風 / medium / 製品設定 cap 2 + 60fps]
echo   2. 同じシーンを比較用の旧既定で [--pacing legacy = 60fps・fence なし・可変 dt]
echo   3. 木 900 本 [近景 ortho 16 / 強風 / medium / 製品設定 cap 2 + 60fps / ストレス試験]
echo   4. 複合シーン [木・水・マグマ・鉱石・宝箱 / ortho 16 / medium / 製品設定 cap 2 + 60fps]
echo   0. 終了
echo.
set /p "SEL=番号を選んでください [0-4]: "

:dispatch
if "%SEL%"=="0" goto :end
set "EXE=quarter_viewer.exe"
set "SCENE="
set "OPTS="
if "%SEL%"=="1" set "SCENE=field_60x60_envfx_e5b0" & set "OPTS=--ortho 23 --cam-target 29.5,0.7,29.5 --wind-speed 4 --envfx-quality medium --pacing product --pace-graph"
if "%SEL%"=="2" set "SCENE=field_60x60_envfx_e5b0" & set "OPTS=--ortho 23 --cam-target 29.5,0.7,29.5 --wind-speed 4 --envfx-quality medium --pacing legacy --pace-graph"
if "%SEL%"=="3" set "SCENE=foliage_900" & set "OPTS=--ortho 16 --cam-target 15.95,0.7,15.95 --wind-speed 8 --envfx-quality medium --pacing product --pace-graph"
if "%SEL%"=="4" set "SCENE=combo_envfx_e5b0" & set "OPTS=--ortho 16 --cam-target 30,0.7,13 --wind-speed 4 --envfx-quality medium --pacing product --pace-graph"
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
if not exist "%SCN%\%SCENE%.scene" goto :gen
goto :run

:gen
echo [INFO] シーンを生成します...
if not exist "%PY%" (
  echo [ERROR] %PY% がありません。setup.ps1 で venv を整備してください。
  goto :fail
)
if not exist "outputs\envfx\foliage_glb\envfx_tree_sakura.glb" "%PY%" scripts\build_envfx_foliage_fixtures.py
"%PY%" scripts\run_envfx_e5b0_bench.py scenes
if not exist "%SCN%\%SCENE%.scene" (
  echo [ERROR] %SCN%\%SCENE%.scene を生成できませんでした。
  goto :fail
)

:run
echo.
echo  ----- 操作キー -----
echo   F3 : フレーム時間グラフの表示/非表示 [緑 = 17.5 ms 以下 / 黄 = 33.3 ms 以下 / 赤 = それ以上]
echo   U  : FPS 上限の解除/復帰     Y : 風の切替     X : EnvFX ON/OFF     G : 影     D : DoF
echo   WASD / 矢印 : ヒーロー移動 [Shift でダッシュ]     Q / E : カメラ回転     マウス左ドラッグ : 視点
echo   ホイール : ズーム     Tab : ヒーロー切替     O : 宝箱     Space : 攻撃     R : 視点リセット
echo   F12 : スクリーンショット     ESC : 終了
echo  --------------------
echo   確認ポイント: 画面左下のグラフと FPS。移動・攻撃中に赤/黄の棒が出ないか、U で上限を外したときの違い、
echo                 2 番[legacy]は旧既定（60fps・fence なし・可変 dt）。上限なしで大きな停止が出る環境があるのは --pacing uncapped。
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
