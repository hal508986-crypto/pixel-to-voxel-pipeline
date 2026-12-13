<#
.SYNOPSIS
  Bootstrap local dependencies for pixel-to-voxel-pipeline (Windows x64).

.DESCRIPTION
  Sets up an isolated local environment inside this repository without touching global tools:
    1. Creates .venv and installs requirements.txt
    2. Downloads Froxel v0.4.0 Windows x64 binary (MIT) + verifies SHA-256
    3. Downloads raylib 5.5 MSVC x64 SDK (zlib) + verifies SHA-256
    4. Installs official Khronos gltf-validator (Apache-2.0) into external/gltf-validator
    5. Optionally builds viewer/build/quarter_viewer.exe via MSVC 2022
#>
param(
    [switch]$SkipViewerBuild
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$ExtDir = Join-Path $RepoRoot "external"
New-Item -ItemType Directory -Force -Path $ExtDir | Out-Null

Write-Host "=== 1. Python Virtual Environment (.venv) ===" -ForegroundColor Cyan
$VenvDir = Join-Path $RepoRoot ".venv"
if (-not (Test-Path $VenvDir)) {
    python -m venv $VenvDir
}
& (Join-Path $VenvDir "Scripts\python.exe") -m pip install --upgrade pip
& (Join-Path $VenvDir "Scripts\python.exe") -m pip install -r (Join-Path $RepoRoot "requirements.txt")

Write-Host "`n=== 2. Froxel v0.4.0 (MIT License) ===" -ForegroundColor Cyan
$FroxelDir = Join-Path $ExtDir "froxel-bin\v0.4.0"
$FroxelZip = Join-Path $FroxelDir "froxel-0.4.0-windows-x64.zip"
$FroxelExe = Join-Path $FroxelDir "froxel-0.4.0-windows-x64\froxel.exe"
$FroxelSha = "0FA68F9D7D3A7421C0DDAD70EE38EF9A6501BA0EA347CC6F897E353BE0277BAB"
New-Item -ItemType Directory -Force -Path $FroxelDir | Out-Null
if (-not (Test-Path $FroxelExe)) {
    $url = "https://github.com/theromis/Froxel/releases/download/v0.4.0/froxel-0.4.0-windows-x64.zip"
    Invoke-WebRequest -Uri $url -OutFile $FroxelZip
    $actual = (Get-FileHash $FroxelZip -Algorithm SHA256).Hash
    if ($actual -ne $FroxelSha) {
        throw "Froxel SHA-256 mismatch! Expected $FroxelSha, got $actual"
    }
    Expand-Archive -Path $FroxelZip -DestinationPath $FroxelDir -Force
}
Write-Host "Froxel ready: $FroxelExe" -ForegroundColor Green

Write-Host "`n=== 3. raylib 5.5 MSVC x64 (zlib License) ===" -ForegroundColor Cyan
$RaylibDir = Join-Path $ExtDir "raylib"
$RaylibZip = Join-Path $RaylibDir "raylib-5.5_win64_msvc16.zip"
$RaylibH = Join-Path $RaylibDir "raylib-5.5_win64_msvc16\include\raylib.h"
$RaylibSha = "8D046084D12353183E701EF4C9D276C21FCD3243C2A368091FABFB2769B8507C"
New-Item -ItemType Directory -Force -Path $RaylibDir | Out-Null
if (-not (Test-Path $RaylibH)) {
    $url = "https://github.com/raysan5/raylib/releases/download/5.5/raylib-5.5_win64_msvc16.zip"
    Invoke-WebRequest -Uri $url -OutFile $RaylibZip
    $actual = (Get-FileHash $RaylibZip -Algorithm SHA256).Hash
    if ($actual -ne $RaylibSha) {
        throw "raylib SHA-256 mismatch! Expected $RaylibSha, got $actual"
    }
    Expand-Archive -Path $RaylibZip -DestinationPath $RaylibDir -Force
}
Write-Host "raylib ready: $RaylibDir" -ForegroundColor Green

Write-Host "`n=== 4. Khronos glTF-Validator (Apache-2.0) ===" -ForegroundColor Cyan
$ValDir = Join-Path $ExtDir "gltf-validator"
New-Item -ItemType Directory -Force -Path $ValDir | Out-Null
if (-not (Test-Path (Join-Path $ValDir "node_modules\gltf-validator"))) {
    Push-Location $ValDir
    try {
        if (-not (Test-Path "package.json")) { npm init -y | Out-Null }
        npm install gltf-validator
    } finally {
        Pop-Location
    }
}
Write-Host "Khronos gltf-validator ready: $ValDir" -ForegroundColor Green

if (-not $SkipViewerBuild) {
    Write-Host "`n=== 5. Build C++ Quarter-View Viewer ===" -ForegroundColor Cyan
    & powershell -ExecutionPolicy Bypass -File (Join-Path $RepoRoot "viewer\build.ps1")
}

Write-Host "`nSetup complete!" -ForegroundColor Green
