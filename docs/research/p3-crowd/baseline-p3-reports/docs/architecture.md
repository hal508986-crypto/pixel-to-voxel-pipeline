# システム全体アーキテクチャ

## 1. 設計原則
本基盤は、正式素体 `voxel_base3h_ref`（70 vox/m、112 vox / 1.600 m、96×96×114 基準グリッド、16 ボーン、A-pose 30.5°、剛体バインド、256×1 共通パレット）を唯一の正本とし、**オフライン造形（Python）** と **ゲーム実行時処理（C++17）** をバイナリ境界 `vxbin_v1.0` で明確に分離する。

## 2. データフロー
1. **オフライン生成・監査（Python）**:
   - `scripts/generate_parts.py`: 24 モジュラーパーツの疎ボクセル NPZ＋メタデータ生成
   - `scripts/validate.py`: P2.1 ペア別独立衝突監査、Khronos glTF Validator、本家 `audit_animation.py` 検証
   - `scripts/export_runtime_bin.py`: `.vxbase` / `.vxskel` / `.vxanim` / `.vxpart` および `runtime_manifest.json` 書き出し
2. **実行時ランタイム（C++17, `runtime/include/`）**: 12 の独立責務へ分割。
   - `vx_binary.hpp`: `vxbin_v1.0` コンテナ検証（magic / version / CRC32）とローダ
   - `vx_types.hpp`: 座標空間・スロット・ボーン・パレット・メトリクス型定義
   - `asset_registry.hpp`: 素体・骨格・4 クリップ・24 パーツ・互換ルールの一元管理
   - `deterministic_rng.hpp`: PCG32 + 整数重み抽選による `CharacterGenerator`
   - `character_composer.hpp`: Hide マスク、Paint/Overlay/Replace/Attachment 合成、3D 局所 AO、ボーン別タイト AABB Greedy Meshing、LOD0/1/2 生成
   - `mesh_cache.hpp`: パレット非依存の形状キーによるメッシュキャッシュ＆LRU 退避
   - `palette_runtime.hpp`: 256×1 パレットの動的生成と Strategy A/B/C/D 出力
   - `animation_system.hpp`: 16 ボーン剛体 FK、`PoseCache`（145 KB 共有テーブル）、距離／画面サイズ間引き
   - `crowd_manager.hpp`: `R0〜R4` 描画パス制御、フラスタム＆距離カリング、LOD 切替、ソフトラスタライザ検証
   - `runtime/shaders/voxel_crowd_instanced.{vs,fs}`: OpenGL 3.3 / raylib 5.5 向け GPU インスタンシング＋2D パレットアトラス `texelFetch` シェーダ

## 3. 参照正本・リビジョン
- Upstream Commit SHA: `73bfb56c720c8cfdc70d94117c4d15a9890fb561`
- Binary Format: `vxbin_v1.0`
- Catalog Revision: `7141710130df4db3`
