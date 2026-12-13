# R13 破壊デモ(destructible_demo.exe)をビルドする。raylib は external/raylib を使用（既存ビューワーと同じ手順）。
param([string]$OutDir = "")
$ErrorActionPreference = "Stop"
$viewerDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent $viewerDir
if (-not $OutDir) { $OutDir = Join-Path $repoRoot "outputs\r13\build" }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$raylibDir = Join-Path $repoRoot "external\raylib\raylib-5.5_win64_msvc16"
$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vsRoot = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
$vcvars = Join-Path $vsRoot "VC\Auxiliary\Build\vcvars64.bat"
$src = Join-Path $viewerDir "src\destructible_demo.cpp"
$exe = Join-Path $OutDir "destructible_demo.exe"
$inc = Join-Path $raylibDir "include"; $lib = Join-Path $raylibDir "lib"
# /fp:precise: 衝突の浮動小数がCPUマイクロアーキで変わらないよう fast は使わない
$cmd = "call `"$vcvars`" >nul && cl /nologo /utf-8 /std:c++17 /O2 /EHsc /MD /fp:precise /I`"$inc`" `"$src`" /Fo`"$OutDir\\`" /Fe`"$exe`" /link /LIBPATH:`"$lib`" raylibdll.lib opengl32.lib user32.lib gdi32.lib winmm.lib shell32.lib"
cmd.exe /d /c $cmd
if ($LASTEXITCODE -ne 0) { throw "destructible_demo build failed ($LASTEXITCODE)." }
Copy-Item (Join-Path $lib "raylib.dll") (Join-Path $OutDir "raylib.dll") -Force
Write-Host "Build succeeded: $exe"
