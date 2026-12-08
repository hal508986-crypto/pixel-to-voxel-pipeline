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

$exePath = Join-Path $buildDir "voxel_model_viewer.exe"
$srcMain = Join-Path $viewerDir "src\model_viewer.cpp"
$srcDlg = Join-Path $viewerDir "src\win_file_dialog.cpp"
$incDir = Join-Path $raylibDir "include"
$libDir = Join-Path $raylibDir "lib"

$cmd = "`"$vcvars`" >nul && cl /nologo /utf-8 /std:c++17 /O2 /Oi /Ot /GL /fp:fast /EHsc /MD /I`"$incDir`" `"$srcMain`" `"$srcDlg`" /Fo`"$buildDir\\`" /Fe`"$exePath`" /link /LTCG /LIBPATH:`"$libDir`" raylibdll.lib comdlg32.lib opengl32.lib user32.lib"
Write-Host "Building voxel_model_viewer.exe with MSVC x64..."
cmd /c $cmd
if ($LASTEXITCODE -ne 0) {
    throw "Build failed with exit code $LASTEXITCODE"
}

Copy-Item (Join-Path $libDir "raylib.dll") (Join-Path $buildDir "raylib.dll") -Force
Write-Host "Build succeeded: $exePath"
