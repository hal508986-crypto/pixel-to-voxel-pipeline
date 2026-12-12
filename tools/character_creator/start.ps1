param([int]$Port = 8191)
$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$python = Join-Path $repoRoot '.venv\Scripts\python.exe'
$dataRoot = Join-Path $repoRoot 'outputs\character_creator'
$pidPath = Join-Path $dataRoot 'service.pid'
$stdoutPath = Join-Path $dataRoot 'service.stdout.log'
$stderrPath = Join-Path $dataRoot 'service.stderr.log'
if (-not (Test-Path -LiteralPath $python)) { throw "Python venv not found: $python" }
if (Test-Path -LiteralPath $pidPath) {
    $oldPid = [int](Get-Content -Raw -Encoding UTF8 -LiteralPath $pidPath)
    $oldProcess = Get-Process -Id $oldPid -ErrorAction SilentlyContinue
    if ($oldProcess) { throw "Character Creator already has a tracked process (PID $oldPid). Run status.ps1 or stop.ps1 first." }
    Remove-Item -LiteralPath $pidPath -Force
}
$listener = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue |
    Where-Object { $_.LocalAddress -in @('127.0.0.1', '::1', '0.0.0.0', '::') }
if ($listener) { throw "Port $Port is already in use by PID $($listener[0].OwningProcess). Choose another port." }
$allowedHosts = @('localhost', '127.0.0.1')
$tailscale = Get-Command -Name 'tailscale.exe' -ErrorAction SilentlyContinue
if ($tailscale) {
    $tailState = (& $tailscale.Source status --json | ConvertFrom-Json)
    if ($tailState.BackendState -eq 'Running' -and $tailState.Self.DNSName) {
        $allowedHosts += $tailState.Self.DNSName.TrimEnd('.')
        $allowedHosts += $tailState.Self.HostName
    }
}
$env:CC_ALLOWED_HOSTS = ($allowedHosts | Select-Object -Unique) -join ','
$process = Start-Process -FilePath $python `
    -ArgumentList @('-m', 'uvicorn', 'tools.character_creator.app:app', '--host', '127.0.0.1', '--port', "$Port", '--workers', '1') `
    -WorkingDirectory $repoRoot -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput $stdoutPath -RedirectStandardError $stderrPath
[System.IO.File]::WriteAllText($pidPath, "$($process.Id)`n", [System.Text.UTF8Encoding]::new($false))
$baseUrl = "http://127.0.0.1:$Port"
$ready = $false
for ($attempt = 0; $attempt -lt 40; $attempt++) {
    Start-Sleep -Milliseconds 250
    try {
        $health = Invoke-RestMethod -Uri "$baseUrl/api/health" -TimeoutSec 2
        if ($health.status -eq 'ok') { $ready = $true; break }
    } catch { }
}
if (-not $ready) {
    if (Get-Process -Id $process.Id -ErrorAction SilentlyContinue) { Stop-Process -Id $process.Id -Force }
    Remove-Item -LiteralPath $pidPath -Force -ErrorAction SilentlyContinue
    throw "Service did not become healthy. Inspect $stderrPath"
}
Write-Output "Character Creator running at $baseUrl (PID $($process.Id)); logs: $stdoutPath, $stderrPath"
Write-Output "Allowed Host names: $env:CC_ALLOWED_HOSTS"
