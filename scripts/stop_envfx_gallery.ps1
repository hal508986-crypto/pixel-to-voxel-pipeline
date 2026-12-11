param()

$ErrorActionPreference = 'Stop'
$TempRoot = Join-Path $env:TEMP 'pixel-to-voxel-envfx-gallery'
$StateFile = Join-Path $TempRoot 'server.json'
$RouteRecord = Join-Path $TempRoot 'serve-route.json'
$RoutePath = '/envfx-gallery'

if (-not (Test-Path -LiteralPath $StateFile)) {
    Write-Output 'ギャラリー配信のPID記録がありません。'
    exit 0
}
$State = Get-Content -Raw -Encoding UTF8 -LiteralPath $StateFile | ConvertFrom-Json
$Process = Get-CimInstance Win32_Process -Filter "ProcessId = $($State.pid)" -ErrorAction SilentlyContinue
if ($Process -and $Process.CommandLine -like '*envfx_gallery_server.py*') {
    if (-not (Test-Path -LiteralPath $RouteRecord)) {
        throw 'Serveルートの記録がないため、安全に解除できません。手動でTailscale Serveの状態を確認してください。'
    }
    $Route = Get-Content -Raw -Encoding UTF8 -LiteralPath $RouteRecord | ConvertFrom-Json
    if ($Route.scheme -eq 'https' -and $Route.port -eq 443) {
        $ServeState = (& tailscale serve status --json | ConvertFrom-Json)
        if ($LASTEXITCODE -ne 0) { throw 'Tailscale Serveの状態を確認できません。ルートを変更せず終了します。' }
        $Listener = @($ServeState.Web.PSObject.Properties | Where-Object { $_.Name -match ':443$' })
        $Handler = if ($Listener.Count -eq 1) { $Listener[0].Value.Handlers.PSObject.Properties[$RoutePath] }
        $HandlerCount = if ($Listener.Count -eq 1) { @($Listener[0].Value.Handlers.PSObject.Properties).Count } else { 0 }
        if ($Listener.Count -ne 1 -or $HandlerCount -ne 1 -or
            -not $Handler) {
            throw 'HTTPS :443 のルートが記録と一致しないか、他のパスも使われています。変更せず終了します。'
        }
        $ExpectedProxy = "http://127.0.0.1:$($State.port)"
        if ($Handler.Value.Proxy -ne $ExpectedProxy) {
            throw 'HTTPS :443 の転送先が記録と一致しません。変更せず終了します。'
        }
        $RouteOutput = & tailscale serve --yes --https=443 --set-path=$RoutePath off 2>&1
    } elseif ($Route.scheme -eq 'http' -and $Route.port -eq 8189) {
        $ServeState = (& tailscale serve status --json | ConvertFrom-Json)
        if ($LASTEXITCODE -ne 0) { throw 'Tailscale Serveの状態を確認できません。ルートを変更せず終了します。' }
        $Listener = @($ServeState.Web.PSObject.Properties | Where-Object { $_.Name -match ':8189$' })
        $Handler = if ($Listener.Count -eq 1) { $Listener[0].Value.Handlers.PSObject.Properties[$RoutePath] }
        $HandlerCount = if ($Listener.Count -eq 1) { @($Listener[0].Value.Handlers.PSObject.Properties).Count } else { 0 }
        if ($Listener.Count -ne 1 -or $HandlerCount -ne 1 -or
            -not $Handler) {
            throw 'HTTP :8189 のルートが記録と一致しないか、他のパスも使われています。変更せず終了します。'
        }
        $ExpectedProxy = "http://127.0.0.1:$($State.port)"
        if ($Handler.Value.Proxy -ne $ExpectedProxy) {
            throw 'HTTP :8189 の転送先が記録と一致しません。変更せず終了します。'
        }
        $RouteOutput = & tailscale serve --yes --http=8189 off 2>&1
    } else {
        throw 'Serveルート記録のポートまたは方式が想定外です。'
    }
    if ($LASTEXITCODE -ne 0) {
        throw "Tailscale Serve の $RoutePath を解除できません。配信を停止せずに残しました: $RouteOutput"
    }
    Stop-Process -Id $State.pid -Force
    Write-Output "環境FXギャラリーを停止しました (PID $($State.pid), port $($State.port))。"
    Write-Output '既存のHTTP :8188ルートは保持されています。'
} else {
    Write-Output '記録されたPIDはこのギャラリー配信プロセスではありません。誤停止を避けて終了します。'
}
