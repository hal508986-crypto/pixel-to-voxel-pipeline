param()

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $RepoRoot '.venv\Scripts\python.exe'
$TempRoot = Join-Path $env:TEMP 'pixel-to-voxel-live-scene'
$StateFile = Join-Path $TempRoot 'server.json'
$RouteRecord = Join-Path $TempRoot 'serve-route.json'
$StdoutLog = Join-Path $TempRoot 'server.stdout.log'
$StderrLog = Join-Path $TempRoot 'server.stderr.log'
$RoutePath = '/live-scene'
$PublicPort = 8190

if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw "Python venv が見つかりません: $Python" }
if (Test-Path -LiteralPath $StateFile) {
    $Old = Get-Content -Raw -Encoding UTF8 -LiteralPath $StateFile | ConvertFrom-Json
    $Process = Get-CimInstance Win32_Process -Filter "ProcessId = $($Old.pid)" -ErrorAction SilentlyContinue
    if ($Process -and $Process.CommandLine -like '*live_scene_server.py*') {
        throw "ライブビューは既に起動しています (PID $($Old.pid), port $($Old.port))。停止は scripts\stop_live_scene.ps1 を実行してください。"
    }
    Remove-Item -LiteralPath $StateFile -Force
}

$CurrentServe = (& tailscale serve status 2>&1 | Out-String)
if ($LASTEXITCODE -ne 0) { throw ('Tailscale Serve の状態を取得できません: ' + $CurrentServe) }
if ($CurrentServe -match ':8190|/live-scene') {
    throw 'Tailscale Serve の8190番または/live-sceneルートが既に使われています。既存設定を保持するため変更しません。'
}

New-Item -ItemType Directory -Force -Path $TempRoot | Out-Null
$Server = Start-Process -FilePath $Python -ArgumentList @(
    'scripts\live_scene_server.py', '--port', '0', '--port-file', $StateFile
) -WorkingDirectory $RepoRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput $StdoutLog -RedirectStandardError $StderrLog
for ($Attempt = 0; $Attempt -lt 40 -and -not (Test-Path -LiteralPath $StateFile); $Attempt++) {
    Start-Sleep -Milliseconds 250
    if ($Server.HasExited) { break }
}
if (-not (Test-Path -LiteralPath $StateFile)) { throw "ローカル配信を起動できませんでした。ログ: $StderrLog" }
$State = Get-Content -Raw -Encoding UTF8 -LiteralPath $StateFile | ConvertFrom-Json
$ServerProcess = Get-CimInstance Win32_Process -Filter "ProcessId = $($State.pid)" -ErrorAction SilentlyContinue
if (-not $ServerProcess -or $ServerProcess.CommandLine -notlike '*live_scene_server.py*') {
    Stop-Process -Id $State.pid -Force -ErrorAction SilentlyContinue
    throw '起動記録のPIDがライブビューサーバーではありません。'
}

try {
    $Health = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$($State.port)/manifest.json" -TimeoutSec 8
    if ($Health.StatusCode -ne 200) { throw "HTTP $($Health.StatusCode)" }
    $ServeOutput = & tailscale serve --yes --bg --http=$PublicPort --set-path=$RoutePath "http://127.0.0.1:$($State.port)" 2>&1
    if ($LASTEXITCODE -ne 0) { throw "Tailscale Serveへの専用ルート追加に失敗しました: $ServeOutput" }
    @{ scheme = 'http'; port = $PublicPort; path = $RoutePath } |
        ConvertTo-Json -Compress |
        Set-Content -Encoding UTF8 -LiteralPath $RouteRecord
} catch {
    Stop-Process -Id $State.pid -Force -ErrorAction SilentlyContinue
    throw "ライブビューを公開できませんでした: $_"
}

$Identity = (& tailscale status --json | ConvertFrom-Json).Self.DNSName.TrimEnd('.')
if (-not $Identity) { throw 'TailscaleのDNS名を取得できませんでした。' }
$Url = "http://$Identity`:$PublicPort$RoutePath/"
Write-Output "ライブ環境ビュー: $Url"
Write-Output "配信PID: $($State.pid) / loopback port: $($State.port)"
Write-Output 'HTTP :8190はTailscale Serveのtailnet内限定ルートです。Funnelは使いません。'
Write-Output '既存の8188 / 8189は変更していません。'
Write-Output ('停止: powershell -ExecutionPolicy Bypass -File "' + $RepoRoot + '\scripts\stop_live_scene.ps1"')
