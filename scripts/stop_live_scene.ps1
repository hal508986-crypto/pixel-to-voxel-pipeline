param()

$ErrorActionPreference = 'Stop'
$TempRoot = Join-Path $env:TEMP 'pixel-to-voxel-live-scene'
$StateFile = Join-Path $TempRoot 'server.json'
$RouteRecord = Join-Path $TempRoot 'serve-route.json'
$RoutePath = '/live-scene'
$PublicPort = 8190

if (-not (Test-Path -LiteralPath $StateFile)) {
    Write-Output 'ライブビューのPID記録がありません。'
    exit 0
}
$State = Get-Content -Raw -Encoding UTF8 -LiteralPath $StateFile | ConvertFrom-Json
$Process = Get-CimInstance Win32_Process -Filter "ProcessId = $($State.pid)" -ErrorAction SilentlyContinue
if (-not $Process -or $Process.CommandLine -notlike '*live_scene_server.py*') {
    throw '記録されたPIDはライブビューサーバーではありません。誤停止を避けて終了します。'
}
if (-not (Test-Path -LiteralPath $RouteRecord)) { throw '専用Serveルートの記録がありません。設定を変更せず終了します。' }
$Route = Get-Content -Raw -Encoding UTF8 -LiteralPath $RouteRecord | ConvertFrom-Json
if ($Route.scheme -ne 'http' -or $Route.port -ne $PublicPort -or $Route.path -ne $RoutePath) {
    throw 'Serveルート記録が想定した8190番/live-sceneと一致しません。'
}
$ServeState = (& tailscale serve status --json | ConvertFrom-Json)
if ($LASTEXITCODE -ne 0) { throw 'Tailscale Serveの状態を確認できません。ルートを変更せず終了します。' }
$Listener = @($ServeState.Web.PSObject.Properties | Where-Object { $_.Name -match ':8190$' })
$Handler = if ($Listener.Count -eq 1) { $Listener[0].Value.Handlers.PSObject.Properties[$RoutePath] }
$HandlerCount = if ($Listener.Count -eq 1) { @($Listener[0].Value.Handlers.PSObject.Properties).Count } else { 0 }
$ExpectedProxy = "http://127.0.0.1:$($State.port)"
if ($Listener.Count -ne 1 -or $HandlerCount -ne 1 -or -not $Handler -or $Handler.Value.Proxy -ne $ExpectedProxy) {
    throw '8190番のルートが記録と一致しないか、別パスも使われています。既存設定を保持して終了します。'
}
$RouteOutput = & tailscale serve --yes --http=8190 off 2>&1
if ($LASTEXITCODE -ne 0) { throw "Tailscale Serveの専用ルートを解除できませんでした: $RouteOutput" }
Stop-Process -Id $State.pid -Force
Remove-Item -LiteralPath $RouteRecord -Force -ErrorAction SilentlyContinue
Write-Output "ライブビューを停止しました (PID $($State.pid), loopback port $($State.port))。"
Write-Output '8188 / 8189の配信設定は変更していません。'
