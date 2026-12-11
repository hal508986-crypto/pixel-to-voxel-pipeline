# 環境FX素材ビューアーの起動・停止

## 起動

リポジトリルートから PowerShell で実行する。

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start_envfx_gallery.ps1
```

起動スクリプトはPython標準ライブラリのHTTPサーバーを `127.0.0.1` のOS割当空きポートで起動し、Tailscale Serveに `http://<このPCのMagicDNS名>:8189/envfx-gallery/` を追加する。このtailnetではHTTPS Serveが無効で、既存のHTTP `:8188` listenerには既存 `/` 以外を追加できなかったため、別のHTTP `:8189` を使う。HTTP Serveはtailnet内限定で、Funnelは使わない。既存のHTTP `:8188` `/` ルートは変更しない。ルート追加に失敗した場合はギャラリー配信も終了する。

配信ポート・PID・ログは `%TEMP%\pixel-to-voxel-envfx-gallery\` に記録する。リポジトリ全体のファイル一覧は公開せず、ビューアーHTMLと `scripts/envfx_gallery_server.py` に列挙した `outputs/envfx` のPNGディレクトリだけを許可する。サーバーはGET/HEAD専用で、単一byte Rangeをサポートする。

## 停止

```powershell
powershell -ExecutionPolicy Bypass -File scripts\stop_envfx_gallery.ps1
```

停止スクリプトは起動時に記録したTailscale ServeのHTTP `:8189 /envfx-gallery` だけを解除し、起動記録にあるPIDのコマンドラインがギャラリーサーバーと一致した場合に限って停止する。Serveルート解除に失敗した場合、配信プロセスは止めずにエラーで終了する。

## 状態確認・再起動

```powershell
tailscale serve status
Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $env:TEMP 'pixel-to-voxel-envfx-gallery\server.json')
```

再起動は停止後に起動コマンドをもう一度実行する。Tailscale ServeのHTTPS証明書はMagicDNS名を使う。別端末からアクセスするときは、その端末も同じtailnetに接続している必要がある。
