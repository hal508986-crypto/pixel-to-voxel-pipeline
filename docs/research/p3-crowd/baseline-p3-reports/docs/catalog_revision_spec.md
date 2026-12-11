# コンテンツベース版管理仕様（8 識別子）

## 1. 8 識別子の分離定義
`scripts/core/revision.py` は正規化済みセマンティック JSON（キー昇順・最小区切り）およびソート済み非圧縮 NPZ 配列の SHA-256 先頭 16 桁（`base_revision` は Git Commit SHA 全文）から以下を算出する。

| 識別子 | 現行値 | 変化トリガー |
|---|---|---|
| `base_revision` | `73bfb56c720c8cfdc70d94117c4d15a9890fb561` | 正式素体リポジトリの更新 |
| `skeleton_revision` | `e03aac451126acf0` | 16 ボーン定義・ピボット変更 |
| `animation_revision` | `65ac6820a32c203a` | 4 クリップのキーフレーム変更 |
| `catalog_revision` | `7141710130df4db3` | 24 パーツの NPZ 造形・メタデータ変更 |
| `palette_revision` | `b789983ee3767a32` | `configs/palette.json` 変更 |
| `npc_rules_revision` | `ba9078b0e00b098d` | `npc_profiles.json` / `color_harmonies.json` 変更 |
| `generator_version` | `npc_gen_p2.1.0_pcg32` | PCG32 抽選ロジック変更 |
| `binary_format_version` | `vxbin_v1.0` | `vxbin` コンテナ構造変更 |

## 2. セーブデータ・キャッシュ無効化ルール
- **MeshCache キー**: `catalog_revision` + `skeleton_revision` + 正規化パーツ ID 配列 + `lod_level`（`palette_revision` を含めないため、色変更でメッシュ再生成は発生しない）。
- **NPC シード再現性検証**: `catalog_revision` + `npc_rules_revision` + `generator_version` の 3 点が一致すれば、全プラットフォームで同一シードから同一 NPC が復元される。
