<#
.SYNOPSIS
  HD-2D ピクセル×ボクセル リアルタイム対話プレビューを起動する（1280x720・60fps）。
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\launch_hd2d_preview.ps1
  powershell -ExecutionPolicy Bypass -File scripts\launch_hd2d_preview.ps1 -Scene cave -Mode 3d
#>
param(
    [ValidateSet('diorama', 'field', 'cave')][string]$Scene = 'field',
    [ValidateSet('dgpu', 'igpu')][string]$Gpu = 'dgpu',
    [ValidateSet('sprite', '3d')][string]$Mode = 'sprite',
    [ValidateSet('mixed_res', 'full_lowres')][string]$Resolution = 'mixed_res',
    [int]$AutoCloseFrames = 0
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$exeName = if ($Gpu -eq 'dgpu') { 'hd2d_scene_viewer_dgpu.exe' } else { 'hd2d_scene_viewer.exe' }
$exe = Join-Path $root "viewer\build\$exeName"
$spec = Join-Path $root "outputs\sprites\p4_review\presets\$Scene.json"
if (-not (Test-Path -LiteralPath $exe)) { throw "ビューワーが未ビルドです: $exe （viewer\build_hd2d_scene.ps1 を実行）" }
if (-not (Test-Path -LiteralPath $spec)) {
    $python = Join-Path $root '.venv\Scripts\python.exe'
    Write-Host "プリセットを生成します: $spec"
    & $python (Join-Path $root 'scripts\make_hd2d_presets.py')
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $spec)) { throw 'プリセット生成に失敗しました。' }
}
$viewerArgs = @('--interactive', '--scene-spec', $spec, '--render-mode', $Mode, '--resolution-mode', $Resolution)
if ($AutoCloseFrames -gt 0) { $viewerArgs += @('--auto-close-frames', $AutoCloseFrames) }
Write-Host "起動: $Scene / $Gpu / $Mode / $Resolution  （Esc で終了、Tab でキー一覧）"
Push-Location $root
try { & $exe @viewerArgs; exit $LASTEXITCODE } finally { Pop-Location }
