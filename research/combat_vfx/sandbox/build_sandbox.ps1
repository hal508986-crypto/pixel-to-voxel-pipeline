$ErrorActionPreference = "Stop"

$outDirArg = ""
for ($i = 0; $i -lt $args.Count; $i++) {
    $a = [string]$args[$i]
    if (($a -eq "--out-dir" -or $a -eq "-OutDir") -and ($i + 1 -lt $args.Count)) {
        $outDirArg = [string]$args[$i + 1]
        $i++
    } elseif ($a -like "--out-dir=*") {
        $outDirArg = $a.Substring("--out-dir=".Length)
    }
}

$sandboxDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$combatVfxDir = Split-Path -Parent $sandboxDir
$researchDir = Split-Path -Parent $combatVfxDir
$repoRoot = Split-Path -Parent $researchDir

$raylibDir = Join-Path $repoRoot "external\raylib\raylib-5.5_win64_msvc16"
$viewerSrcDir = Join-Path $repoRoot "viewer\src"
$viewerShaderDir = Join-Path $repoRoot "viewer\shaders"

if ([string]::IsNullOrWhiteSpace($outDirArg)) {
    $buildDir = Join-Path $repoRoot "outputs\combat_vfx_poc0\build"
} elseif ([System.IO.Path]::IsPathRooted($outDirArg)) {
    $buildDir = $outDirArg
} else {
    $buildDir = Join-Path $repoRoot $outDirArg
}

$outShaderDir = Join-Path $buildDir "shaders"
New-Item -ItemType Directory -Force -Path $buildDir | Out-Null
New-Item -ItemType Directory -Force -Path $outShaderDir | Out-Null

$vswhere = (Get-Command vswhere.exe -CommandType Application -ErrorAction SilentlyContinue).Source
if (-not $vswhere) {
    $vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
}
if (-not (Test-Path -LiteralPath $vswhere)) { throw 'vswhere.exe was not found.' }
$vsRoot = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if ($LASTEXITCODE -ne 0 -or -not $vsRoot) { throw 'MSVC x64 was not found.' }
$vcvars = Join-Path $vsRoot "VC\Auxiliary\Build\vcvars64.bat"
if (-not (Test-Path $vcvars)) { throw "vcvars64.bat not found at $vcvars" }

$srcMain = Join-Path $sandboxDir "vfx_poc0.cpp"
$incRaylib = Join-Path $raylibDir "include"
$libRaylib = Join-Path $raylibDir "lib"
$exePath = Join-Path $buildDir "vfx_poc0.exe"
$sandboxExePath = Join-Path $buildDir "vfx_sandbox.exe"

$oldPath = $env:Path
try {
    $env:Path = "$(Split-Path -Parent $vswhere);$env:Path"
    $cmd = "call `"$vcvars`" >nul && cl /nologo /utf-8 /std:c++17 /O2 /Oi /Ot /EHsc /MD /I`"$incRaylib`" /I`"$viewerSrcDir`" `"$srcMain`" /Fo`"$buildDir\\`" /Fe`"$exePath`" /link /LIBPATH:`"$libRaylib`" raylibdll.lib opengl32.lib"
    Write-Host "Building vfx_poc0.exe with MSVC x64 -> $buildDir"
    cmd.exe /d /c $cmd
    if ($LASTEXITCODE -ne 0) { throw "vfx_poc0 build failed ($LASTEXITCODE)." }
    Copy-Item -LiteralPath $exePath -Destination $sandboxExePath -Force
    Write-Host "Build succeeded: $exePath (and vfx_sandbox.exe)"
} finally {
    $env:Path = $oldPath
}

$dll = Join-Path $libRaylib 'raylib.dll'
$dstDll = Join-Path $buildDir 'raylib.dll'
if (-not (Test-Path -LiteralPath $dstDll) -or
    (Get-FileHash -LiteralPath $dll).Hash -ne (Get-FileHash -LiteralPath $dstDll).Hash) {
    Copy-Item -LiteralPath $dll -Destination $dstDll -Force
}

foreach ($sh in @('outline_post.fs', 'voxel_lit.vs', 'voxel_lit.fs', 'voxel_instanced_static.vs')) {
    Copy-Item -LiteralPath (Join-Path $viewerShaderDir $sh) -Destination (Join-Path $outShaderDir $sh) -Force
}
Copy-Item -LiteralPath (Join-Path $viewerShaderDir 'outline_post.fs') -Destination (Join-Path $buildDir 'outline_post.fs') -Force
Write-Host "Copied raylib.dll and viewer shaders to $buildDir"
