@echo off
rem ============================================================
rem E5a 樹木の風揺れ (EnvFX) 目視確認ランチャー
rem   使い方: launch_envfx_e5a_viewer.bat [1-5]   (引数なしでメニュー表示)
rem   風: --wind-speed 0..8 [m/s]   品質: --envfx-quality low^|medium^|high
rem ============================================================
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"

rem 
set "PY=.venv\Scripts\python.exe"
set "SCN=outputs\envfx\scenes"
set "SEL=%~1"

if not defined SEL goto :menu
goto :dispatch

:menu
echo.
echo  ===== E5a 樹木の風揺れ 目視確認ビューワー =====
echo   1. 30x30 実マップ [樹木差し替え版 / 昼 / 通常風 4 m/s / medium / dGPU / ortho 23]
echo   2. 30x30 実マップ [同上を強風 8 m/s で]
echo   3. 4 樹種の近景 [桜・紅葉・松・オーク / 強風 8 m/s / medium / dGPU]
echo   4. 樹木 900 本 [近景 ortho 16 / 強風 / medium / dGPU]
echo   5. 30x30 実マップ [iGPU quarter_viewer.exe / low = 推奨設定 / 通常風 / ortho 23]
echo   0. 終了
echo.
set /p "SEL=番号を選んでください [0-5]: "

:dispatch
if "%SEL%"=="0" goto :end
set "EXE="
set "SCENE="
set "OPTS="
if "%SEL%"=="1" set "EXE=quarter_viewer_dgpu.exe" & set "SCENE=field_30x30_envfx_e5a" & set "OPTS=--ortho 23 --cam-target 14.5,0.7,14.5 --wind-speed 4 --envfx-quality medium"
if "%SEL%"=="2" set "EXE=quarter_viewer_dgpu.exe" & set "SCENE=field_30x30_envfx_e5a" & set "OPTS=--ortho 23 --cam-target 14.5,0.7,14.5 --wind-speed 8 --envfx-quality medium"
if "%SEL%"=="3" set "EXE=quarter_viewer_dgpu.exe" & set "SCENE=foliage_close_e5a" & set "OPTS=--ortho 4.4 --cam-target 0.8,0.85,0.95 --cam-pitch 21 --shadow --wind-speed 8 --envfx-quality medium"
if "%SEL%"=="4" set "EXE=quarter_viewer_dgpu.exe" & set "SCENE=foliage_900" & set "OPTS=--ortho 16 --shadow --wind-speed 8 --envfx-quality medium"
if "%SEL%"=="5" set "EXE=quarter_viewer.exe" & set "SCENE=field_30x30_envfx_e5a" & set "OPTS=--ortho 23 --cam-target 14.5,0.7,14.5 --wind-speed 4 --envfx-quality low"
if not defined EXE (
  echo [ERROR] 無効な番号です: %SEL%
  goto :fail
)

rem --- 実行ファイル確認 ---
if not exist "viewer\build\%EXE%" (
  echo [ERROR] viewer\build\%EXE% がありません。先に viewer\build.ps1 でビルドしてください。
  goto :fail
)

rem --- 樹木 GLB・シーンが無ければ自動生成 ---
if not exist "outputs\envfx\foliage_glb\envfx_tree_sakura.glb" goto :gen
if not exist "%SCN%\%SCENE%.scene" goto :gen
goto :run

:gen
echo [INFO] E5a 樹木フィクスチャ GLB とシーンを生成します...
if not exist "%PY%" (
  echo [ERROR] %PY% がありません。setup.ps1 で venv を整備してください。
  goto :fail
)
"%PY%" scripts\build_envfx_foliage_fixtures.py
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
echo   Y : 風の切替 [無風 / 通常 4 m/s / 強風 8 m/s の順]
echo   X : EnvFX ON/OFF 切替 [OFF で樹木が静止。揺れの有無を比較]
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
