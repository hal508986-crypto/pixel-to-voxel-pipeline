$ErrorActionPreference = "Stop"

$viewerDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent $viewerDir
$raylibDir = Join-Path $repoRoot "external\raylib\raylib-5.5_win64_msvc16"
$buildDir = Join-Path $viewerDir "build"
New-Item -ItemType Directory -Force -Path $buildDir | Out-Null

$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vsRoot = & $vswhere -latest -products * -property installationPath
$vcvars = Join-Path $vsRoot "VC\Auxiliary\Build\vcvars64.bat"
if (-not (Test-Path $vcvars)) {
    throw "vcvars64.bat not found at $vcvars"
}

$exePath = Join-Path $buildDir "quarter_viewer.exe"
$srcMain = Join-Path $viewerDir "src\main.cpp"
$srcSys = Join-Path $viewerDir "src\sysinfo.cpp"
$incDir = Join-Path $raylibDir "include"
$libDir = Join-Path $raylibDir "lib"

$cmd = "`"$vcvars`" >nul && cl /nologo /std:c++17 /O2 /Oi /Ot /GL /fp:fast /EHsc /MD /I`"$incDir`" `"$srcMain`" `"$srcSys`" /Fo`"$buildDir\\`" /Fe`"$exePath`" /link /LTCG /LIBPATH:`"$libDir`" raylibdll.lib psapi.lib opengl32.lib"
Write-Host "Building quarter_viewer.exe with MSVC x64..."
cmd /c $cmd
if ($LASTEXITCODE -ne 0) {
    throw "Build failed with exit code $LASTEXITCODE"
}

Copy-Item (Join-Path $libDir "raylib.dll") (Join-Path $buildDir "raylib.dll") -Force
Write-Host "Build succeeded: $exePath"
