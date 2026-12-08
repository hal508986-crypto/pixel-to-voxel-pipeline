param([ValidateSet("sprite_baker", "sprite_relight")][string] $Target = "sprite_baker")
$ErrorActionPreference = "Stop"

$viewerDir = $PSScriptRoot
$raylibDir = Join-Path (Split-Path -Parent $viewerDir) "external\raylib\raylib-5.5_win64_msvc16"
$buildDir = Join-Path $viewerDir "build"
$vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio\Installer\vswhere.exe"
$vsRoot = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if ($LASTEXITCODE -ne 0 -or -not $vsRoot) { throw "MSVC x64 was not found." }
$vcvars = Join-Path $vsRoot "VC\Auxiliary\Build\vcvars64.bat"
$env:SPRITE_BAKER_VCVARS = $vcvars
$env:Path = "$(Split-Path -Parent $vswhere);$env:Path"
$compilerEnv = & cmd.exe /d /c 'call "%SPRITE_BAKER_VCVARS%" >nul & if errorlevel 1 (exit /b 1) else (set)'
if ($LASTEXITCODE -ne 0) { throw "vcvars64.bat failed." }
foreach ($line in $compilerEnv) {
    if ($line -match '^(PATH|INCLUDE|LIB|LIBPATH)=(.*)$') {
        [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2], 'Process')
    }
}

New-Item -ItemType Directory -Force -Path $buildDir | Out-Null
$dll = Join-Path $raylibDir "lib\raylib.dll"
$sharedDll = Join-Path $buildDir "raylib.dll"
if (Test-Path -LiteralPath $sharedDll) {
    if ((Get-FileHash -LiteralPath $dll).Hash -ne (Get-FileHash -LiteralPath $sharedDll).Hash) {
        throw "viewer/build/raylib.dll differs from the supplied DLL."
    }
} else {
    Copy-Item -LiteralPath $dll -Destination $sharedDll
}

$exe = Join-Path $buildDir "$Target.exe"
& cl.exe /nologo /utf-8 /std:c++17 /W4 /O2 /EHsc /MD "/I$raylibDir\include" `
    "$viewerDir\src\$Target.cpp" "/Fo$buildDir\$Target.obj" "/Fe$exe" `
    /link "/LIBPATH:$raylibDir\lib" raylibdll.lib opengl32.lib
if ($LASTEXITCODE -ne 0) { throw "$Target build failed ($LASTEXITCODE)." }
Write-Host "Build succeeded: $exe"
