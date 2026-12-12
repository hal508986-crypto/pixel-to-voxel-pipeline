$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$dataRoot = Join-Path $repoRoot 'outputs\character_creator'
$pidPath = Join-Path $dataRoot 'service.pid'
if (-not (Test-Path -LiteralPath $pidPath)) { Write-Output 'Character Creator: stopped'; exit 0 }
$servicePid = [int](Get-Content -Raw -Encoding UTF8 -LiteralPath $pidPath)
$process = Get-CimInstance Win32_Process -Filter "ProcessId = $servicePid" -ErrorAction SilentlyContinue
if (-not $process -or $process.CommandLine -notlike '*uvicorn tools.character_creator.app:app*') {
    Write-Output 'Character Creator: stopped (stale PID file)'; exit 1
}
try {
    $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8191/api/health' -TimeoutSec 3
    Write-Output "Character Creator: $($health.status), PID $servicePid, assets $($health.assets), catalog $($health.catalog_revision)"
} catch { Write-Output "Character Creator: process running but health check failed; PID $servicePid"; exit 1 }
