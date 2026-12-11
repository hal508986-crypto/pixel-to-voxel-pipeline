# E8.1 preset loader の単体テストをビルドして実行する。
param([string]$OutDir = "")
$ErrorActionPreference = "Stop"

$viewerDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent $viewerDir
if (-not $OutDir) { $OutDir = Join-Path $repoRoot "outputs\envfx\e8\e8_1\build" }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$vswhere = (Get-Command vswhere.exe -CommandType Application -ErrorAction SilentlyContinue).Source
if (-not $vswhere) { $vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe" }
if (-not (Test-Path -LiteralPath $vswhere)) { throw 'vswhere.exe was not found.' }
$vsRoot = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if ($LASTEXITCODE -ne 0 -or -not $vsRoot) { throw 'MSVC x64 was not found.' }
$vcvars = Join-Path $vsRoot "VC\Auxiliary\Build\vcvars64.bat"
$raylibInclude = Join-Path $repoRoot "external\raylib\raylib-5.5_win64_msvc16\include"
$source = Join-Path $viewerDir "tests\envfx_preset_test.cpp"
$exe = Join-Path $OutDir "envfx_preset_test.exe"
$oldPath = $env:Path
try {
    $env:Path = "$(Split-Path -Parent $vswhere);$env:Path"
    $cmd = "call `"$vcvars`" >nul && cl /nologo /utf-8 /std:c++17 /EHsc /I`"$raylibInclude`" `"$source`" /Fo`"$OutDir\\`" /Fe`"$exe`" && `"$exe`""
    cmd.exe /d /c $cmd
    if ($LASTEXITCODE -ne 0) { throw "envfx_preset_test failed ($LASTEXITCODE)." }
} finally {
    $env:Path = $oldPath
}
Write-Host "E8.1 preset tests passed: $exe"
