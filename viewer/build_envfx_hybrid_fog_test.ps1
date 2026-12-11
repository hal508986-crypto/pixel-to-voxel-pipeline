$ErrorActionPreference = 'Stop'
$viewerDir = $PSScriptRoot
$repoRoot = Split-Path -Parent $viewerDir
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
if (-not (Test-Path -LiteralPath $vswhere)) { throw 'vswhere.exe was not found.' }
$vsRoot = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if ($LASTEXITCODE -ne 0 -or -not $vsRoot) { throw 'MSVC x64 was not found.' }
$vcvars = Join-Path $vsRoot 'VC\Auxiliary\Build\vcvars64.bat'
$raylibInclude = Join-Path $repoRoot 'external\raylib\raylib-5.5_win64_msvc16\include'
$outDir = Join-Path $repoRoot 'outputs\envfx\e8\e8_2\build'
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$source = Join-Path $viewerDir 'tests\envfx_hybrid_fog_test.cpp'
$exe = Join-Path $outDir 'envfx_hybrid_fog_test.exe'
$oldPath = $env:Path
try {
    $env:Path = "$(Split-Path -Parent $vswhere);$env:Path"
    $compilerEnv = & cmd.exe /d /c "call `"$vcvars`" >nul & set"
    if ($LASTEXITCODE -ne 0) { throw 'vcvars64.bat failed.' }
    foreach ($line in $compilerEnv) {
        if ($line -match '^(PATH|INCLUDE|LIB|LIBPATH)=(.*)$') {
            [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2], 'Process')
        }
    }
    & cl.exe /nologo /utf-8 /std:c++17 /EHsc "/I$raylibInclude" $source "/Fo$outDir\envfx_hybrid_fog_test.obj" "/Fe$exe"
    if ($LASTEXITCODE -ne 0) { throw "envfx_hybrid_fog_test build failed ($LASTEXITCODE)." }
    Push-Location $repoRoot
    try { & $exe; if ($LASTEXITCODE -ne 0) { throw "envfx_hybrid_fog_test failed ($LASTEXITCODE)." } }
    finally { Pop-Location }
} finally {
    $env:Path = $oldPath
}
Write-Host "Hybrid fog tests passed: $exe"
