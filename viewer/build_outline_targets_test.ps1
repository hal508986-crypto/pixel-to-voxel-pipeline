# outline_targets.h の単体テスト exe をビルドする（raylib 非依存。出力: outputs/envfx/e5bp/build/outline_targets_test.exe）。
param([string]$OutDir = "")
$ErrorActionPreference = "Stop"

$viewerDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent $viewerDir
if (-not $OutDir) { $OutDir = Join-Path $repoRoot "outputs\envfx\e5bo\build" }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$vswhere = (Get-Command vswhere.exe -CommandType Application -ErrorAction SilentlyContinue).Source
if (-not $vswhere) { $vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe" }
if (-not (Test-Path -LiteralPath $vswhere)) { throw 'vswhere.exe was not found.' }
$vsRoot = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if ($LASTEXITCODE -ne 0 -or -not $vsRoot) { throw 'MSVC x64 was not found.' }
$vcvars = Join-Path $vsRoot "VC\Auxiliary\Build\vcvars64.bat"

$src = Join-Path $viewerDir "tests\outline_targets_test.cpp"
$exe = Join-Path $OutDir "outline_targets_test.exe"
$oldPath = $env:Path
try {
    $env:Path = "$(Split-Path -Parent $vswhere);$env:Path"
    $cmd = "call `"$vcvars`" >nul && cl /nologo /utf-8 /std:c++17 /O2 /EHsc /W4 `"$src`" /Fo`"$OutDir\\`" /Fe`"$exe`""
    cmd.exe /d /c $cmd
    if ($LASTEXITCODE -ne 0) { throw "outline_targets_test build failed ($LASTEXITCODE)." }
} finally {
    $env:Path = $oldPath
}
Write-Host "Build succeeded: $exe"
