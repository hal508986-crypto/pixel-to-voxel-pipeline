$ErrorActionPreference = "Stop"
& (Join-Path $PSScriptRoot "build_sprite_baker.ps1") -Target sprite_relight
