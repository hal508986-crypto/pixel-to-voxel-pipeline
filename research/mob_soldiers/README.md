# mob_soldiers — 量産モブ兵スターターセット研究モジュール

`voxel_base3h_ref`（3頭身・`70.0 vox/m`・Y-up / `+Z` forward / `Y=0.0` 接地）と完全互換の、**顔なし・静的ベースポーズ・64px遠景識別特化・陣営色一括差し替え対応**モブ兵ビルダーです。

## 設計構成

- `palettes.py`: 役割別固定パレットスロット `C0`–`C6`（各 6 階調 3D AO＋トップライト）と 4 勢力プリセット（`empire` / `rebel` / `mercenary` / `neutral`）、馬の自然毛色スロット（`bay` / `white`）、および `swap_glb_faction()` によるジオメトリ無変更の 1 コマンド陣営色差し替え。
  - `C0`: 素体ベース（既定 `clay`＝兵科・兜シルエットが最も際立つ無彩色白ベース、パレット引数 `skin="peach"` で単色肌色へも即時切替可）
  - `C1`: 主体布色（チュニック・ローブ・馬衣ベース）
  - `C2`: 副布色（ズボン・袖・マント裏・巻布）
  - `C3`: 革（ベルト・ブーツ・鞘・鞍・手綱・ポーチ）
  - `C4`: 金属（兜・胸当て・肩鎧・武器刃・盾枠）
  - `C5`: 陣営差し色（羽根飾り・タバード・紋章・旗・肩帯・馬衣縁）
  - `C6`: 特殊色（杖宝玉・薬瓶・回復十字）
- `parts.py`:
  - `scripts/build_voxel_base3h_ref.py` の `build_body_voxels()` / `build_arm_local_voxels()` を共通素体土台として流用。
  - `research/mount_horse/build_warhorse.py` の `build_horse_voxels()` を読み取り専用流用し、`cloth -> C1`, `gold -> C5`, `leather -> C3` へ再写像。
  - 頭装備・背中装備・右手武器（`Weapon_R`）・左手装備（`Offhand_L`）をすべて独立グリッドで Greedy Meshing し、体と武器・盾が癒着しないレイヤー分離構造。
  - 歩兵は `--tier light|standard` に対応。
- `build_mobs.py`: 静的 glTF 2.0 GLB エクスポーター（アニメーション 0、`uint16` 自動プリミティブ分割、`256×1 NEAREST + CLAMP_TO_EDGE`、`Y_min == 0.0` 厳密接地）。

## 収録 11 兵科

- **Phase 1 基本歩兵**: `swordsman` / `spearman` / `axeman` / `archer` / `mage` / `apothecary`
- **Phase 2 重装・旗手・騎兵**: `heavy_infantry` / `heavy_spearman` / `flagbearer` / `light_cavalry` / `lancer_cavalry`

## CLI コマンド例

```powershell
# スターターセット一括生成（全11兵科 + light差分 + 4陣営色デモ）
.\.venv\Scripts\python.exe -m research.mob_soldiers.build_mobs --starter-set --out-dir outputs\mob_soldiers_starter

# 単体・指定条件で生成
.\.venv\Scripts\python.exe -m research.mob_soldiers.build_mobs --class apothecary --tier light --faction rebel --out-dir outputs\mob_soldiers_check

# 既存 GLB の陣営色パレットだけを 1 コマンド差し替え
.\.venv\Scripts\python.exe -m research.mob_soldiers.build_mobs --swap-glb outputs\mob_soldiers_starter\all_classes_empire\swordsman_standard_empire.glb --faction mercenary --out outputs\mob_soldiers_check\swordsman_mercenary.glb

# テスト実行
.\.venv\Scripts\pytest.exe research\mob_soldiers\tests -q
```
