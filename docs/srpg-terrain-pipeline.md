# SRPG モジュラー地形・プロップ・複数マス山岳パイプライン

SRPG 戦場マップ用の静的タイル・遮蔽プロップ・建築・モジュラー川/橋・複数マス山岳・開閉アニメ付き宝箱を一括生成＆Khronos 検証する手順書です。

> **造形規約の正本**: 新規アセットは **24 vox/tile（1マス=1.0m）を既定**とし、建物・地形・小物・樹木は **数式で3Dを直接積みます**（8 vox/tile の手打ち4面図は旧版）。解像度・方式の選び方・品質ルーブリック・実装規約・30×30 広大マップ／非尖鋭山岳設計・リアルタイム DoF／シャドウ設計は [voxel-asset-guideline.md](voxel-asset-guideline.md)（§1〜§10）を正とします。根拠と再現テスト手順は [voxel-quality-findings.md](voxel-quality-findings.md)、タイル仕様契約は [srpg_tile_schema.json](../configs/srpg_tile_schema.json) を参照してください。

---

## 1. 汎用モジュラー地形・山岳・宝箱

- **モジュラー地形・遮蔽樹木・自動接続川・橋（20種, 24×12×24 vox/tile）**:
  ```powershell
  .\.venv\Scripts\python.exe scripts\srpg_terrain_builder.py --out outputs\srpg_terrain --tile-vox 24
  ```
- **複数マス山岳スカルプト＆シームレスタイル自動スライス**:
  ```powershell
  .\.venv\Scripts\python.exe scripts\mountain_slicer.py --config configs\mountain_range_example.json --out outputs\srpg_mountain
  ```
- **開閉アニメーション付き SRPG 宝箱（3ランク, 4ボーン, `Closed`/`Open`/`Opened`/`Close`）**:
  ```powershell
  .\.venv\Scripts\python.exe scripts\build_interactive_chests.py --out outputs\srpg_chests
  ```

---

## 2. バイオーム・拠点シーン（現行 24 vox/tile 数式版）

### 魔王城の玉座の間
- **v2（現行・数式 24 vox）**: 床・壁・柱・燭台・水晶・旗・松明・欄干を `scripts/procedural_castle.py` で数式化。ガーゴイル・玉座・髑髏は `scripts/procedural_statues.py` で **48 vox/tile**（GLB の実寸は 1.0 m のまま）、絨毯階段のみ旧版。
  ```powershell
  .\.venv\Scripts\python.exe scripts\build_srpg_demon_castle_v2.py
  ```
  - ブラウザ用ビューワー: `scripts/export_scene_viewer.py --scene-dir outputs/srpg_demon_castle_v2`（港町とは別データ）。
  - 部分フットプリントのプロップ（旗・壁飾り等）は `scripts/glb_pivot.py` でタイル中心基準の位置へ戻してから Khronos 検証する（共有の `normalize_grid_glb_in_place` は bbox 中心へ寄せるため）。
- **v1（参考画像ベースの紫×緋×溶岩タイル21種, 24 vox/tile）**:
  ```powershell
  .\.venv\Scripts\python.exe scripts\build_srpg_demon_castle.py
  ```

### 港町
- **v3（現行・数式, 23×18マス, 24 vox/tile）**: v2 と同じ配置で全アセットを数式から生成（地形 `procedural_terrain.py`・建物 `procedural_building.py`・小物 `procedural_props.py`・木 `procedural_tree.py`）。ブラウザ用ビューワー `viewer.html` は `scripts/export_scene_viewer.py --scene-dir outputs/srpg_harbor_town_v3`。
  ```powershell
  .\.venv\Scripts\python.exe scripts\build_srpg_harbor_town_v3.py
  ```
- **（旧版）港町 v1（参考画像 → 手打ち4面図 → ボクセル化, 8 vox/tile）**:
  1. 参考画像: 画像生成エージェントに等角ボクセルアートを出させ `outputs/harbor_town/reference/` に保存。指示は [agent-voxel-art-reference-prompt.md](agent-voxel-art-reference-prompt.md) の共通ブロックを使用。
  2. 画像を読み、プロップごとに正面・側面・（必要なら）上面を `configs/harbor_town_pixel_art/*.txt` へ手打ち（行末の ` *N` で N 行繰り返し）。
  3. ビルド（4面図→PNG正本→Visual Hull→GLB→Khronos検証→実機撮影まで一括）:
     ```powershell
     .\.venv\Scripts\python.exe scripts\build_srpg_harbor_town.py
     ```
- **（旧版）港町 v2（疎な SRPG 向け構成, 8 vox/tile）**: 参考画像 `outputs/harbor_town_v2/reference/`、v1 のプロップ＋新規5種（`cottage_l/s`・`chapel`・`warehouse_wide`・`well`）。
  ```powershell
  .\.venv\Scripts\python.exe scripts\build_srpg_harbor_town_v2.py
  ```

---

## 3. C++ 実機ジオラマ撮影

```powershell
.\.venv\Scripts\python.exe scripts\build_srpg_diorama_demo.py
```

単体・ラインナップ確認の共通品質ゲートと `quarter_viewer.exe` 手順は [four-view-voxel-workflow.md](four-view-voxel-workflow.md) Step 5〜6 を参照してください。
