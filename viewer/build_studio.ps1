$ErrorActionPreference = "Stop"

$studioDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent $studioDir
$raylibDir = Join-Path $repoRoot "external\raylib\raylib-5.5_win64_msvc16"
$buildDir = Join-Path $studioDir "build"
$objDir = Join-Path $buildDir "studio_obj"
New-Item -ItemType Directory -Force -Path $buildDir | Out-Null
New-Item -ItemType Directory -Force -Path $objDir | Out-Null

$vswhere = (Get-Command vswhere.exe -CommandType Application -ErrorAction SilentlyContinue).Source
if (-not $vswhere) {
    $vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
}
if (-not (Test-Path -LiteralPath $vswhere)) { throw 'vswhere.exe was not found.' }
$vsRoot = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if ($LASTEXITCODE -ne 0 -or -not $vsRoot) { throw 'MSVC x64 was not found.' }
$vcvars = Join-Path $vsRoot "VC\Auxiliary\Build\vcvars64.bat"
if (-not (Test-Path $vcvars)) {
    throw "vcvars64.bat not found at $vcvars"
}

$incDir = Join-Path $raylibDir "include"
$libDir = Join-Path $raylibDir "lib"
$studioSrcDir = Join-Path $studioDir "studio"
$viewerSrcDir = Join-Path $studioDir "src"
$exePath = Join-Path $buildDir "voxel_studio_viewer.exe"

$sources = @(
    (Join-Path $studioSrcDir "win_platform.cpp"),
    (Join-Path $studioSrcDir "asset_browser.cpp"),
    (Join-Path $studioSrcDir "combat_vfx_runtime.cpp"),
    (Join-Path $studioSrcDir "envfx_runtime.cpp"),
    (Join-Path $studioSrcDir "render_pipeline.cpp"),
    (Join-Path $studioSrcDir "studio_ui.cpp"),
    (Join-Path $studioSrcDir "app_main.cpp")
)

$quotedSources = ($sources | ForEach-Object { "`"$_`"" }) -join " "

# raylib.lib in external/raylib is compiled with /MD (MSVCRT), so link statically with raylib.lib using /MD.
$oldPath = $env:Path
try {
    $env:Path = "$(Split-Path -Parent $vswhere);$env:Path"
    $cmd = "call `"$vcvars`" >nul && cl /nologo /utf-8 /std:c++17 /O2 /Oi /Ot /GL /fp:fast /EHsc /MD /I`"$repoRoot`" /I`"$incDir`" /I`"$studioSrcDir`" /I`"$viewerSrcDir`" $quotedSources /Fo`"$objDir\\`" /Fe`"$exePath`" /link /LTCG /LIBPATH:`"$libDir`" raylib.lib winmm.lib gdi32.lib user32.lib shell32.lib ole32.lib comdlg32.lib uuid.lib opengl32.lib"
    Write-Host "Building standalone voxel_studio_viewer.exe with MSVC x64 (static raylib.lib, embedded shaders)..."
    cmd.exe /d /c $cmd
    if ($LASTEXITCODE -ne 0) { throw "voxel_studio_viewer build failed ($LASTEXITCODE)." }
    Write-Host "Build succeeded: $exePath"
} finally {
    $env:Path = $oldPath
}
