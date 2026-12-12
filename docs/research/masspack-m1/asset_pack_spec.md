# モジュラー素材パック納品規格 v1.1

## 正本と固定契約

正式な対象は `voxel_base3h_ref`、16ボーン骨格、`Idle / Walk / Dash / Jump`、256×1共通パレット、`vxbin_v1.0` です。納品側で素体、骨格、アニメーション、パレット、NPC乱数仕様を複製・変更しません。変更が必要な場合は、別revisionの研究提案として提出し、既存revisionとの互換性を示します。

素材の形状と生成パラメータの正本は、素材ごとの `.spec.json` と素材固有生成関数です。共通生成処理はパックへ複製せず、参照revisionを記録します。生成器は `tools/character_creator/rebuild.py` のローカル許可済みアダプターからのみ実行します。納品ZIP内のPython、実行ファイル、シェルスクリプトは受領時に自動実行しません。

## カテゴリ・slot・ID

| slot | 用途 | M1名前空間例 |
|---|---|---|
| `hair` | 髪 | `hair_001` |
| `face` | 顔 | `face_001` |
| `upper` | 上衣・胴装備 | `outfit_001` |
| `lower` | 下衣 | `lower_<pack>_<name>` |
| `feet` | 靴 | `feet_<pack>_<name>` |
| `headwear` | 頭装備 | `acc_<pack>_hat_<name>` |
| `back` | 背中装備 | `acc_<pack>_back_<name>` |

IDは小文字ASCII、英数字と `_` のみ、パック名前空間を含めて一意にします。既存IDの再利用は禁止です。既存IDと同じIDを使う場合は、素材内容が完全に同一であることを検証できる再納品に限ります。異なるrevisionは拒否します。新カテゴリはslot契約、bone/space値、合成方式、互換ルールを含む提案を先に提出してください。

## ZIP構造

```text
<pack_id>/
  README.md
  manifest.json
  handoff.md
  research_report_<pack_id>.md
  schemas/asset_spec.schema.json
  configs/revisions.json
  categories/<category>/specs/<asset_id>.spec.json
  generators/<category>.py
  previews/<asset_id>_<view>.png
  reports/ab_evaluation.json
```

`manifest.json` はファイル相対パス、サイズ、SHA-256、パックID、schema version、対象素体・骨格・モーション・パレットrevision、生成器API版を列挙します。絶対パス、認証値、個人情報、生成済みの巨大キャッシュは含めません。パストラバーサル、正規化後の重複パス、リンク、個別/合計展開上限に抵触するZIPは受理しません。

## `.spec.json` と生成器契約

スキーマの実物は `research/masspack_m1/schemas/asset_spec.schema.json` です。必須情報は `asset_id`、`category`、`slot`、表示名、生成関数名、`params`、合成方式、優先順位、所属ボーン、座標空間、非表示マスク、色/素材・パレット割当、互換性、対象revisionです。形状だけでなく、これらすべてをrevision入力に含めます。

現在のM1アダプターは hair / face / outfit / accessory の4カテゴリを扱います。今後の既存カテゴリパックは同じ契約で処理できます。新しい生成APIまたはカテゴリを追加するときは、共通I/Oとテストを実装し、静的監査・コードレビュー・隔離実行を済ませてからローカルの許可済みコードへ登録します。ZIP内コードをそのまま信頼する方式にはしません。

生成出力は正式合成器が読み込める `.meta.json` + `.npz` と `vxbin_v1.0` パートです。Python/C++比較では座標、法線、palette ID、bone ID、三角形面構成と winding、BBoxを検証します。頂点の列挙順だけは正規化して比較できます。浮動小数点許容差は比較レポートに単位と根拠を併記します。

## revision

素材revisionは生成後データだけのハッシュではありません。正規化したspec、ボクセル配列・非表示マスク、slot / compose mode / priority、bone ID、space ID、palette定義、非互換ルール、生成パラメータ、固有生成コード、共通生成器API版を含むコンテンツrevisionです。配列列挙順とNPZ圧縮形式は正規化し、意味が同じ形状が無用にrevision変更しないようにします。

同一ID・同一revisionは冪等再受入、同一ID・異なるrevisionは競合として拒否します。保存済みキャラクター定義はカタログrevision、確定済みパーツID、パーツrevision、配色、seedを保存し、後日の素材追加によって既存外見を暗黙に変更しません。

## 互換性と品質確認

非互換ルールは対称化して検査します。見た目上の適合タグと実測衝突結果を混同しません。動的監査は素体のみの基準との差分を記録し、実際に検査した単体・組合せ、未検証の組合せ、明示的非互換を分けます。すべての組合せを検査したと主張しません。

生成GLBはKhronos glTF Validator、スキン/アニメーション、マテリアル、三角形windingを検査し、固定カメラ・固定配色・固定動作でA/B画像を作ります。代表カテゴリを比較する「パック段階A/B」と、特定素材へ複数回改善を加える「素材単位の反復改善」は、実験表と受入条件を分けて記録します。

## CLI

```powershell
.\.venv\Scripts\python.exe -m tools.character_creator.cli inspect <pack.zip>
.\.venv\Scripts\python.exe -m tools.character_creator.cli validate <pack.zip>
.\.venv\Scripts\python.exe -m tools.character_creator.cli stage <pack.zip>
.\.venv\Scripts\python.exe -m tools.character_creator.cli rebuild --pack-id <id>
.\.venv\Scripts\python.exe -m tools.character_creator.cli rebuild --pack-id <id> --category hair
.\.venv\Scripts\python.exe -m tools.character_creator.cli rebuild --pack-id <id> --asset-id hair_001
.\.venv\Scripts\python.exe -m tools.character_creator.cli preview --pack-id <id> --asset-id hair_001
.\.venv\Scripts\python.exe -m tools.character_creator.cli list
```

`stage` は正式カタログを更新しません。再生成後はステージングカタログとWebプレビューを確認します。明示的なユーザー採用前に `approve` を実行しません。`reject`、`rollback` は履歴を残し、カタログ切替はポインターを原子的に更新します。
