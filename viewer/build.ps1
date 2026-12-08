$ErrorActionPreference = "Stop"

$viewerDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent $viewerDir
$raylibDir = Join-Path $repoRoot "external\raylib\raylib-5.5_win64_msvc16"
$buildDir = Join-Path $viewerDir "build"
New-Item -ItemType Directory -Force -Path $buildDir | Out-Null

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

$srcMain = Join-Path $viewerDir "src\main.cpp"
$srcSys = Join-Path $viewerDir "src\sysinfo.cpp"
$incDir = Join-Path $raylibDir "include"
$libDir = Join-Path $raylibDir "lib"

# vcvars64.bat が vswhere を検索できるよう、このビルド内で PATH を補う。
$oldPath = $env:Path
try {
    $env:Path = "$(Split-Path -Parent $vswhere);$env:Path"
    foreach ($target in @('quarter_viewer', 'quarter_viewer_dgpu')) {
        $define = if ($target -eq 'quarter_viewer_dgpu') { '/DENVFX_REQUEST_DGPU' } else { '' }
        $exePath = Join-Path $buildDir "$target.exe"
        $cmd = "call `"$vcvars`" >nul && cl /nologo /utf-8 /std:c++17 /O2 /Oi /Ot /GL /fp:fast /EHsc /MD $define /I`"$incDir`" `"$srcMain`" `"$srcSys`" /Fo`"$buildDir\\`" /Fe`"$exePath`" /link /LTCG /LIBPATH:`"$libDir`" raylibdll.lib psapi.lib opengl32.lib"
        Write-Host "Building $target.exe with MSVC x64..."
        cmd.exe /d /c $cmd
        if ($LASTEXITCODE -ne 0) { throw "$target build failed ($LASTEXITCODE)." }
        Write-Host "Build succeeded: $exePath"
    }
} finally {
    $env:Path = $oldPath
}

$dll = Join-Path $libDir 'raylib.dll'
$sharedDll = Join-Path $buildDir 'raylib.dll'
if (-not (Test-Path -LiteralPath $sharedDll) -or
    (Get-FileHash -LiteralPath $dll).Hash -ne (Get-FileHash -LiteralPath $sharedDll).Hash) {
    Copy-Item -LiteralPath $dll -Destination $sharedDll -Force
}
