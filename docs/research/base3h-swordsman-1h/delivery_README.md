# 3頭身ボクセル片手剣士 標準リグ・戦闘モーション研究パッケージ

本ディレクトリは、`pixel-to-voxel-pipeline`（基準コミット `82ffd0172ab7419aa3ddf6d3fee243334e81767a`）の公式共通3頭身素体 `voxel_base3h_ref` 上に構築した、再利用可能な**片手剣士標準リグ・標準片手剣アセット・基本戦闘モーション9クリップ**の研究・反復改善成果物一式です。

## 主要成果物クイックガイド
- **研究レポート**: [`research_report.md`](research_report.md)
- **最終統合モデル (GLB)**: [`final_best/swordsman_final.glb`](final_best/swordsman_final.glb)（基本4モーション無改変＋剣士9モーション、全7技術ゲートPASS、独立評価 **86.04 / 100**）
- **独立標準片手剣 (GLB)**: [`final_best/sword_1h.glb`](final_best/sword_1h.glb) ＋ [`final_best/weapon_definition.json`](final_best/weapon_definition.json)
- **オフライン比較検証ビューワー**: [`viewer/comparison_viewer.html`](viewer/comparison_viewer.html)（ブラウザで直接開いて Baseline〜Final Best を同時比較可能）
- **武器交換互換テスト結果**: [`final_best/weapon_swap_test.json`](final_best/weapon_swap_test.json)（短剣46vox・標準剣64vox・長剣80voxすべて全ゲートPASS）
- **再生成スクリプト**: [`sources/rebuild.py`](sources/rebuild.py) ＋ [`sources/requirements.txt`](sources/requirements.txt)

## ディレクトリ構成
- `final_best/` — 最終採用GLB、骨格・モーションJSON、監査/テレメトリ/評価JSON、武器交換テスト、プレビュー画像
- `viewer/` — 自己完結オフライン比較ビューワー HTML と操作ガイド
- `research_report.md` — 総合研究レポート（日本語）
- `manifest.json` — 全主要成果物のファイル一覧と SHA-256 チェックサム
- `reference_analysis/` — 先行研究（Veloren / Cuboidy / KayKit / Quaternius / animated-asset-skill 等）の調査資料
- `stage0_freeze/` — 凍結評価ルーブリック（`swordsman-1h-v1`）
- `baseline/`, `blocking/`, `round_01/`, `round_02/`, `round_03/` — 各反復ステージのGLB・監査・評価JSON・レンダリングプレビュー
- `sources/` — 再生成可能な Python ソースコード一式

## 再生成方法
```bash
pip install -r sources/requirements.txt
python3 sources/rebuild.py --repo /path/to/pixel-to-voxel-pipeline --verify-final
```
