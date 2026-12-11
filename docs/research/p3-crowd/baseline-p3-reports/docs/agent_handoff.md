# 次期開発・コーディングエージェント向け引き継ぎ仕様

## 1. 絶対不変条件（変更禁止）
- 正式素体 `voxel_base3h_ref`（`70 vox/m`, `112 vox`, `96×96×114`, 16 ボーン, A-pose 30.5°, 256×1 パレット）
- 凍結ベースライン `baseline/p1/`, `baseline/p2/` およびスタンドアロン `p2_1/` は上書き禁止
- 参照 Commit SHA: `73bfb56c720c8cfdc70d94117c4d15a9890fb561`

## 2. 現行検証コマンド（変更後は必ず全通過させること）
1. `python3 tests/python/test_p2_1_regressions.py`（4/4 PASS）
2. `node tests/javascript/test_rng_1000.mjs`（1,000/1,000 PASS）
3. `make test`（C++17 バイナリ検証・1,000/1,000 RNG・36/36 Python vs C++ 合成完全一致）

## 3. 次期フェーズ（P4）推奨タスク優先順位
1. **Windows MSVC + raylib 5.5 実機 GPU 統合・実測 FPS 採取**: `runtime/shaders/voxel_crowd_instanced.{vs,fs}` と本家 `voxel_instancing.h` を接続し、RTX 3070 等の実機 GPU で 100 / 500 / 1,000 体のフレームタイムを実測する。
2. **形状アーキタイププール（32〜64 種）＋非同期ワーカースレッド LOD 生成**: Case C 1,000 体での初期ロード `61.95 s` と VRAM `1.16 GB` を、実戦目標（`< 2 s` / `< 128 MB`）へ落とし込む。
3. **職種別アニメーションクリップ拡張**: `.vxanim` 形式は任意クリップ数に対応済みのため、剣振り・詠唱・採掘等のモーションを独立追加し `PoseCache` へ自動登録する。
