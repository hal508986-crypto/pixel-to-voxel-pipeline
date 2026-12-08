$ErrorActionPreference = 'Stop'
$viewer = $PSScriptRoot
$raylib = Join-Path (Split-Path -Parent $viewer) 'external\raylib\raylib-5.5_win64_msvc16'
$destination = Join-Path $viewer 'build'
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
$vsRoot = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if ($LASTEXITCODE -ne 0 -or -not $vsRoot) { throw 'MSVC x64 was not found.' }
$env:HD2D_HYBRID_VCVARS = Join-Path $vsRoot 'VC\Auxiliary\Build\vcvars64.bat'
$env:Path = "$(Split-Path -Parent $vswhere);$env:Path"
$compilerEnv = & cmd.exe /d /c 'call "%HD2D_HYBRID_VCVARS%" >nul & if errorlevel 1 (exit /b 1) else (set)'
if ($LASTEXITCODE -ne 0) { throw 'vcvars64.bat failed.' }
foreach ($line in $compilerEnv) {
    if ($line -match '^(PATH|INCLUDE|LIB|LIBPATH)=(.*)$') {
        [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2], 'Process')
    }
}

New-Item -ItemType Directory -Force -Path $destination | Out-Null
$dll = Join-Path $raylib 'lib\raylib.dll'
$sharedDll = Join-Path $destination 'raylib.dll'
if (Test-Path -LiteralPath $sharedDll) {
    if ((Get-FileHash -LiteralPath $dll).Hash -ne (Get-FileHash -LiteralPath $sharedDll).Hash) {
        throw 'viewer/build/raylib.dll differs from the supplied DLL.'
    }
} else {
    Copy-Item -LiteralPath $dll -Destination $sharedDll
}

foreach ($target in @('hd2d_hybrid_viewer', 'hd2d_hybrid_viewer_dgpu')) {
    $defines = @()
    if ($target -eq 'hd2d_hybrid_viewer_dgpu') { $defines += '/DHD2D_HYBRID_REQUEST_DGPU' }
    $exe = Join-Path $destination "$target.exe"
    & cl.exe /nologo /utf-8 /std:c++17 /W4 /WX /O2 /EHsc /MD @defines "/I$raylib\include" `
        "$viewer\src\hd2d_hybrid_viewer.cpp" "/Fo$destination\$target.obj" "/Fe$exe" `
        /link "/LIBPATH:$raylib\lib" raylibdll.lib opengl32.lib
    if ($LASTEXITCODE -ne 0) { throw "$target build failed ($LASTEXITCODE)." }
    Write-Host "Build succeeded: $exe"
}
