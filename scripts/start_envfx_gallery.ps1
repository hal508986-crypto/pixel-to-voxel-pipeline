param()

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $RepoRoot '.venv\Scripts\python.exe'
$TempRoot = Join-Path $env:TEMP 'pixel-to-voxel-envfx-gallery'
$StateFile = Join-Path $TempRoot 'server.json'
$StdoutLog = Join-Path $TempRoot 'server.stdout.log'
$StderrLog = Join-Path $TempRoot 'server.stderr.log'
$RouteRecord = Join-Path $TempRoot 'serve-route.json'
$RoutePath = '/envfx-gallery'

if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Python venv が見つかりません: $Python"
}
if (Test-Path -LiteralPath $StateFile) {
    $Old = Get-Content -Raw -Encoding UTF8 -LiteralPath $StateFile | ConvertFrom-Json
    $Process = Get-CimInstance Win32_Process -Filter "ProcessId = $($Old.pid)" -ErrorAction SilentlyContinue
    if ($Process -and $Process.CommandLine -like '*envfx_gallery_server.py*') {
        throw "ギャラリー配信は既に起動しています (PID $($Old.pid), port $($Old.port))。停止は scripts\stop_envfx_gallery.ps1 を実行してください。"
    }
    Remove-Item -LiteralPath $StateFile -Force
}

$CurrentServe = (& tailscale serve status 2>&1 | Out-String)
if ($LASTEXITCODE -ne 0) {
    throw ('Tailscale Serve の状態を取得できません: ' + $CurrentServe)
}
if ($CurrentServe.Contains($RoutePath)) {
    throw "Tailscale Serve に既に $RoutePath があります。既存ルートを保持するため自動変更しません。"
}

New-Item -ItemType Directory -Force -Path $TempRoot | Out-Null
$Server = Start-Process -FilePath $Python -ArgumentList @(
    'scripts\envfx_gallery_server.py', '--port', '0', '--port-file', $StateFile
) -WorkingDirectory $RepoRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput $StdoutLog -RedirectStandardError $StderrLog

for ($Attempt = 0; $Attempt -lt 40 -and -not (Test-Path -LiteralPath $StateFile); $Attempt++) {
    Start-Sleep -Milliseconds 250
    if ($Server.HasExited) { break }
}
if (-not (Test-Path -LiteralPath $StateFile)) {
    throw "ギャラリー配信を起動できませんでした。ログ: $StderrLog"
}
$State = Get-Content -Raw -Encoding UTF8 -LiteralPath $StateFile | ConvertFrom-Json
$ServerProcess = Get-CimInstance Win32_Process -Filter "ProcessId = $($State.pid)" -ErrorAction SilentlyContinue
if (-not $ServerProcess -or $ServerProcess.CommandLine -notlike '*envfx_gallery_server.py*') {
    throw '起動記録のPIDがギャラリーサーバーではありません。'
}
try {
    $Health = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$($State.port)/" -TimeoutSec 5
    if ($Health.StatusCode -ne 200) { throw "HTTP $($Health.StatusCode)" }
} catch {
    Stop-Process -Id $State.pid -Force -ErrorAction SilentlyContinue
    throw "loopback配信の確認に失敗しました: $_"
}

$Backend = "http://127.0.0.1:$($State.port)"
$Scheme = 'http'
$PublicPort = 8189
$ServeOutput = & tailscale serve --yes --bg --http=$PublicPort --set-path=$RoutePath $Backend 2>&1
if ($LASTEXITCODE -ne 0) {
    Stop-Process -Id $State.pid -Force -ErrorAction SilentlyContinue
    throw "Tailscale HTTP :$PublicPort への専用ルート追加に失敗しました: $ServeOutput"
}

@{ scheme = $Scheme; port = $PublicPort; path = $RoutePath } |
    ConvertTo-Json -Compress |
    Set-Content -Encoding UTF8 -LiteralPath $RouteRecord

$Identity = (& tailscale status --json | ConvertFrom-Json).Self.DNSName.TrimEnd('.')
if (-not $Identity) {
    throw 'Tailscale の DNS 名を取得できませんでした。'
}
$Url = if ($PublicPort -eq 443) { "https://$Identity$RoutePath/" } else { "http://$Identity`:$PublicPort$RoutePath/" }
Write-Output "環境FXギャラリー: $Url"
Write-Output "配信PID: $($State.pid) / loopback port: $($State.port)"
Write-Output 'Tailscale HTTPS Serveはこのtailnetで未有効のため、専用のHTTP :8189を使用しています（tailnet内限定）。'
Write-Output "既存のHTTP :8188ルートは保持されています。"
Write-Output ('停止: powershell -ExecutionPolicy Bypass -File "' + $RepoRoot + '\scripts\stop_envfx_gallery.ps1"')
