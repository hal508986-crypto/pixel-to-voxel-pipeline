# Webキャラクタークリエイター運用

## 必要環境と起動

Windows PowerShellでリポジトリルートから実行します。

```powershell
.\tools\character_creator\setup.ps1
.\tools\character_creator\start.ps1
.\tools\character_creator\status.ps1
```

初回セットアップ後に依存が無い場合は `setup.ps1 -InstallMissing` を実行します。ローカルURLは `http://127.0.0.1:8191` です。アクセスキーの入力は不要です。ページを開くと村人プリセットを正式合成し、3Dモデルを表示します。

状態を変更するAPIは同一オリジンと許可済みHostを検証します。サービスは `127.0.0.1` のみで待ち受け、リモート接続はtailnet内限定のTailscale Serve経由です。Tailscale ACLでこのPCへのアクセスを信頼できる利用者に限定してください。このアプリはtailnet利用者ごとの書き込み権限を判別しないため、接続を許可されたtailnet利用者はレビューや保存データを変更できます。利用者の追加時にもACLを確認してください。

`start.ps1` はlocalhost/wildcardで8191を使用中のプロセスだけを競合扱いします。Tailscale Serveがtailnet側IPに作るlistenerは、ローカルサービスのbind先 `127.0.0.1` と異なるため除外します。Serve routeを有効にした状態で停止・再起動し、ローカルhealthとHTTPS healthの両方を再確認しました。

停止は `tools/character_creator/stop.ps1`、再起動は stop → start、ログ確認は次のとおりです。

```powershell
Get-Content -Tail 100 -Encoding UTF8 outputs\character_creator\service.stdout.log
Get-Content -Tail 100 -Encoding UTF8 outputs\character_creator\service.stderr.log
```

素材パックを追加したあとは `tools/character_creator/accept.ps1 stage <zip>`、`rebuild` を使います。正式カタログを更新したあとは `reload.ps1` でserviceがcurrent revisionを返すことを確認します。

## Tailscale

必要な場合はtailnet内限定のTailscale Serveを使用し、Funnelは使いません。以下の `<machine-magicdns>` は `tailscale serve status` で確認したホスト名に置き換えてください。ローカルサービスは `127.0.0.1:8191` のみで待ち受けます。

```text
PC: http://127.0.0.1:8191
Phone: https://<machine-magicdns>:8191
```

検証時はPCからHTTPSのhealth APIがHTTP 200、素材100件を返しました。スマートフォンとの疎通は確認しましたが、Safari実機からのページ表示は未確認です。

接続確認:

```powershell
tailscale status
tailscale serve status
Invoke-RestMethod http://127.0.0.1:8191/api/health
curl.exe -fsS "https://<machine-magicdns>:8191/api/health"
```

Serve routeの停止・解除では既存経路を消さず、8191のrouteだけをCLIで指定して解除します（`tailscale serve --https=8191 off`）。PCが停止中、Tailscaleが未接続、またはスマートフォンがtailnetへ接続していない場合は閲覧できません。HTTPS接続に問題がある場合はServe statusとtailscaled logsを確認します。ルーターのport forwardはありません。

## 対応機能と制約

素材の個別選択・取り外し・職業プリセット・seed指定・固定slot再抽選、パレット色変更、Idle / Walk / Dash / Jump、JSON読み書き、合成GLB取得、品質レビュー、2〜3素材の同期比較、64/96/128px縮小比較、コンタクトシート形式のNPC一覧に対応します。

スマートフォン表示は縦画面、safe-area、タッチ回転/ピンチ、ページスクロール抑制、描画pixel ratio上限、WebGL context復帰を実装しています。400×954と393×852 CSS px相当のレイアウトを確認し、393×852では横はみ出しがありません。画面画像は `screenshots/` を参照してください。初回M1.1のshell画像は未認証表示で、肌色修正検証の`skin_after_*`は認証後の正式合成モデルを表示しています。iPhone Safari実機は未確認です。Webの比較用LODは未実装です。LODを生成する正式な質維持ルールが接続されるまで、Web上の簡易decimationは行いません。

HTTPSの接続先は利用環境ごとに確認してください。スマートフォン接続実機テストは未実施の場合、PCからHTTPS疎通した結果と区別します。レビューJSON、キャラクター定義、生成キャッシュは`outputs/character_creator/`に保存され、再起動後も保持されます。終了する場合は停止スクリプトを使います。
