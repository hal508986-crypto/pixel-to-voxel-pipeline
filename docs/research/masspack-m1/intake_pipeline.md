# 素材パック受入・ライフサイクル

## 処理段階

| 段階 | 操作 | 正式カタログ | 結果 |
|---|---|---|---|
| inspect | `cli inspect` | 変更なし | ZIP一覧、展開量、SHA-256 |
| validate | `cli validate` | 変更なし | manifest hash、schema、参照revision、ID/revision競合 |
| stage | `cli stage` | 変更なし | SHA別の受領原本と `imported → staged` 履歴 |
| rebuild | `cli rebuild` | 変更なし | specを正本に再生成し、隔離されたステージングカタログを作成 |
| preview | `cli preview` / Web | 変更なし | 正式合成器でGLB生成。プレビュー済みIDを記録 |
| review | Web素材監査 | 変更なし | 未確認・採用候補・要改善・不採用・保留とコメントを保存 |
| approve | `cli approve` | 新revisionを原子的に追加 | プレビュー済み、確認済み、採用候補の素材だけ採用 |
| reject | `cli reject` | 変更なし | パックまたは素材の不採用記録 |
| rollback | `cli rollback --revision <revision>` | ポインターを原子的に切替 | 旧revisionを保持したまま復元 |

受領ZIPは`outputs/character_creator/packs/<sha256>/source/`へ保存します。ZIP内Pythonコードを受領時に実行しません。M1再生成では納品コードとローカル許可済み生成器をバイト単位で照合し、静的AST監査後に限ってローカル側コードを実行します。新規生成器は人が監査し、ローカル許可済みコードへ登録されるまで再生成対象外です。

## 安全境界

`intake.py` はZip Slip、Windows/Linux区切り文字、重複正規化パス、シンボリックリンク、ファイル数・圧縮後/展開後サイズ制限を検査します。`validate` はmanifestに記録された各ファイルhashを再計算します。ファイル参照は展開先内へ正規化します。

ブラウザーAPIはZIP受領・展開・任意ファイル参照・任意コマンド実行を提供しません。書込みAPIは同一Originとローカルアクセスキーから導出するセッション値を要求します。素材レビューと正式採用は別の操作です。タスクスケジューラ登録、Windowsサービス化、Funnel、ルーター設定は行いません。

## 冪等性とロールバック

同一ZIP SHA-256は二度目のstageで`duplicate_ignored`になります。asset IDは既存revisionが一致し、specと正規化したNPZ配列が一致する場合のみ冪等扱いです。圧縮メタデータだけ異なるNPZバイト列を形状差とは扱いません。異なるID revisionは拒否します。

正式revisionは不変ディレクトリに書き、manifestとruntime manifestを完成させてから`current.json`を置換します。途中エラーでは現在のポインターを維持します。`history.json`から以前のカタログrevisionを選んで戻せます。

## 今回の受入実測

M1 ZIPは481ファイル、展開量56,958,739 bytes、SHA-256 `ba475dd480b0633f98ad0018552ec63ec698b50263c076e20ffcd3ffd58b5f3f`。manifest内480ファイルを検証し、76 asset spec、参照素体/骨格/モーション/パレット一致、既存P2+M1カタログ内revision競合0件、同一revision素材76件を確認しました。同一ZIPを2回stageし、初回`staged`、2回目`duplicate_ignored`を確認しました。

単体 `hair_001`、hairカテゴリ24件、パック全体76件をCLIで再生成しました。いずれもステージングカタログを作り、正式カタログrevisionは変更していません。 M1はすでにPart Aの100素材カタログに統合されているため、今回の重複受入を理由に再承認・再追加はしていません。
