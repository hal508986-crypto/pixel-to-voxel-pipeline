@echo off
rem ============================================================
rem E5b-O 輪郭線（対象だけ・案 A）目視確認ランチャー  [iGPU: quarter_viewer.exe]
rem   使い方: launch_envfx_e5bo_viewer.bat [1-6]   (引数なしでメニュー表示)
rem   --outline-mode targets^|legacy^|off   既定は targets（SceneInst の outline フラグが付いたキャラ・宝箱・プロップだけ。地形・木には付かない）
rem   legacy = 旧方式（全インスタンスを別 RT に描いて外周リングを合成）   off = 輪郭なし
rem   実行中は N キーで targets → legacy → off を切り替える（HUD の Outline 行に現在のモードが出る）
rem   製品設定 = in-flight cap 2 + 60 fps 上限 + 固定時間刻み + 描画補間（E5b-P と同じ）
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
echo  ===== E5b-O 輪郭線 目視確認ビューワー [iGPU] =====
echo   1. 60x60 実マップ [ortho 23 / 輪郭 targets / 製品設定]
echo   2. 同じシーンを旧方式で [--outline-mode legacy: 全インスタンスの輪郭。遅いことの確認用]
echo   3. 同じシーンを輪郭なしで [--outline-mode off]
echo   4. 複合シーン [ortho 16 / targets / 製品設定]
echo   5. ヒーロー近景 [ortho 5 / 木にもフラグを付けたシーン。木に輪郭が付かないことの確認]
echo   6. 対象 16 体 [ヒーローを 16 体並べたシーン / targets。対象数が増えても重くならないことの確認]
echo   0. 終了
echo.
set /p "SEL=番号を選んでください [0-6]: "

:dispatch
if "%SEL%"=="0" goto :end
set "EXE=quarter_viewer.exe"
set "SCENE="
set "DIR=%SCN%"
set "OPTS="
if "%SEL%"=="1" set "SCENE=field_60x60_envfx_e5b0" & set "OPTS=--ortho 23 --cam-target 29.5,0.7,29.5 --wind-speed 4 --envfx-quality medium --pacing product --outline-mode targets --pace-graph"
if "%SEL%"=="2" set "SCENE=field_60x60_envfx_e5b0" & set "OPTS=--ortho 23 --cam-target 29.5,0.7,29.5 --wind-speed 4 --envfx-quality medium --pacing product --outline-mode legacy --pace-graph"
if "%SEL%"=="3" set "SCENE=field_60x60_envfx_e5b0" & set "OPTS=--ortho 23 --cam-target 29.5,0.7,29.5 --wind-speed 4 --envfx-quality medium --pacing product --outline-mode off --pace-graph"
if "%SEL%"=="4" set "SCENE=combo_envfx_e5b0" & set "OPTS=--ortho 16 --cam-target 30,0.7,13 --wind-speed 4 --envfx-quality medium --pacing product --outline-mode targets --pace-graph"
if "%SEL%"=="5" set "SCENE=field_30x30_envfx_e5a_outline" & set "OPTS=--ortho 5 --cam-target 14,0.7,14 --wind-speed 4 --envfx-quality medium --pacing product --outline-mode targets --pace-graph"
if "%SEL%"=="6" set "SCENE=rigged_16" & set "DIR=outputs\envfx\e5bo\scenes" & set "OPTS=--ortho 23 --cam-target 29.5,0.7,29.5 --wind-speed 4 --envfx-quality medium --pacing product --outline-mode targets --pace-graph"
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
"%PY%" scripts\run_envfx_e5bo_bench.py scenes
if not exist "%DIR%\%SCENE%.scene" (
  echo [ERROR] %DIR%\%SCENE%.scene を生成できませんでした。
  goto :fail
)

:run
echo.
echo  ----- 操作キー -----
echo   N  : 輪郭モードの切替 [targets - legacy - off]    F3 : フレーム時間グラフ
echo   U  : FPS 上限の解除/復帰     Y : 風の切替     X : EnvFX ON/OFF     G : 影     D : DoF
echo   WASD / 矢印 : ヒーロー移動 [Shift でダッシュ]     Q / E : カメラ回転     マウス左ドラッグ : 視点
echo   ホイール : ズーム     Tab : ヒーロー切替     O : 宝箱     Space : 攻撃     R : 視点リセット
echo   F12 : スクリーンショット     ESC : 終了
echo  --------------------
echo   確認ポイント: ヒーロー・宝箱だけに黒い輪郭が付き、地形と木には付かない。手前の木や地形に隠れた部分の輪郭が消える。
echo                 攻撃中も武器の先まで輪郭が付く。N で legacy にすると 60x60 では FPS が大きく落ちる（targets は off とほぼ同じ）。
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
