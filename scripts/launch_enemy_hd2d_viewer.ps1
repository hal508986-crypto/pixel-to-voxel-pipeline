<#
.SYNOPSIS
  HD-2D 敵 & VFX ビューワー（クォータービュー 1280x720）を起動する。
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\launch_enemy_hd2d_viewer.ps1
  powershell -ExecutionPolicy Bypass -File scripts\launch_enemy_hd2d_viewer.ps1 -Enemy golem -Mode hybrid -Gpu igpu
#>
param(
    [ValidateSet('blackflame_dragon', 'magma_tiger', 'ice_wolf_guardian', 'golem', 'wyvern', 'skeleton_spear', 'slime_v2', 'zombie')][string]$Enemy = 'blackflame_dragon',
    [ValidateSet('dgpu', 'igpu')][string]$Gpu = 'dgpu',
    [ValidateSet('sprite', 'hybrid', '3d')][string]$Mode = 'sprite',
    [int]$AutoCloseFrames = 0
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$exeName = if ($Gpu -eq 'dgpu') { 'hd2d_enemy_viewer_dgpu.exe' } else { 'hd2d_enemy_viewer.exe' }
$exe = Join-Path $root "viewer\build\$exeName"
$catalog = Join-Path $root 'outputs\enemies_hd2d\enemy_catalog.json'
if (-not (Test-Path -LiteralPath $exe)) { throw "ビューワーが未ビルドです: $exe （viewer\build_hd2d_enemy_viewer.ps1 を実行）" }
if (-not (Test-Path -LiteralPath $catalog)) { throw "カタログがありません: $catalog" }
$viewerArgs = @('--catalog', $catalog, '--enemy', $Enemy, '--mode', $Mode)
if ($AutoCloseFrames -gt 0) { $viewerArgs += @('--auto-close-frames', $AutoCloseFrames) }
Write-Host "起動: $Enemy / $Gpu / $Mode  （Esc で終了、Tab でキー一覧）"
Push-Location $root
try { & $exe @viewerArgs; exit $LASTEXITCODE } finally { Pop-Location }
