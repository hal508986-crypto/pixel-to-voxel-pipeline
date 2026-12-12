$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$dataRoot = Join-Path $repoRoot 'outputs\character_creator'
$pidPath = Join-Path $dataRoot 'service.pid'
if (-not (Test-Path -LiteralPath $pidPath)) { Write-Output 'Character Creator is not running (no PID file).'; exit 0 }
$servicePid = [int](Get-Content -Raw -Encoding UTF8 -LiteralPath $pidPath)
$process = Get-CimInstance Win32_Process -Filter "ProcessId = $servicePid" -ErrorAction SilentlyContinue
if ($process -and $process.CommandLine -like '*uvicorn tools.character_creator.app:app*' -and $process.ExecutablePath -like '*\.venv\Scripts\python.exe') {
    Stop-Process -Id $servicePid -Force
    Write-Output "Stopped Character Creator (PID $servicePid)."
} elseif ($process) {
    throw "PID $servicePid no longer belongs to the Character Creator; process was left untouched."
} else {
    Write-Output 'Tracked process was already stopped.'
}
Remove-Item -LiteralPath $pidPath -Force
