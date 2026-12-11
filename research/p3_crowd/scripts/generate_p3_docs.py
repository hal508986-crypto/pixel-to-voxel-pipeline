#!/usr/bin/env python3
"""Generate all 17 standalone technical docs in docs/, knowledge_index.json, README.md, and manifest.json."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
DOCS.mkdir(parents=True, exist_ok=True)

RM = json.loads((ROOT / "outputs" / "bin" / "runtime_manifest.json").read_text(encoding="utf-8"))
REV = RM["revisions"]

DOC_SPECS: list[tuple[str, str, str, list[str], str]] = [
    (
        "architecture.md",
        "システム全体アーキテクチャ",
        "オフライン生成（Python）から独自バイナリ（vxbin_v1.0）、C++17 ランタイム（12責務分離）、OpenGL 3.3 / raylib 5.5 群衆描画までの全体設計。",
        ["architecture", "runtime", "pipeline", "cpp17"],
        f"""# システム全体アーキテクチャ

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
   - `runtime/shaders/voxel_crowd_instanced.{{vs,fs}}`: OpenGL 3.3 / raylib 5.5 向け GPU インスタンシング＋2D パレットアトラス `texelFetch` シェーダ

## 3. 参照正本・リビジョン
- Upstream Commit SHA: `{REV["base_revision"]}`
- Binary Format: `{REV["binary_format_version"]}`
- Catalog Revision: `{REV["catalog_revision"]}`
""",
    ),
    (
        "modular_asset_spec.md",
        "モジュラーアセット仕様",
        "正式素体 voxel_base3h_ref に適合するスロット定義、PartVoxelData 9 フィールド、座標空間、パレット帯域の仕様。",
        ["assets", "slots", "voxel", "schema"],
        """# モジュラーアセット仕様

## 1. 継承する正式素体規格（不変）
| 項目 | 仕様値 |
|---|---|
| 素体 ID | `voxel_base3h_ref` |
| ボクセル密度 | `70 vox/m` |
| 素体全高 | `112 vox / 1.600 m` |
| 基準グリッド | `96 × 96 × 114` |
| 基本造形単位 / 細部造形単位 | `2 × 2 × 2 vox` / `1 vox` |
| 骨格・ポーズ | Root を含む 16 ボーン / A-pose 30.5° / 剛体バインド |
| 座標系 | GLB Y-up / +Z forward（素体生成空間から `gx=(x-48)/70, gy=z/70, gz=(48-y)/70`） |

## 2. スロット体系と 24 パーツ構成
スロットは `hair` / `face` / `upper` / `lower` / `feet` / `headgear` / `accessory` の 7 種。各スロットは排他（1 キャラクターにつき各スロット最大 1 パーツ）であり、`incompatible_assets` により帽子×ボリューム髪などの干渉組合せを明示的に禁止する。

## 3. `PartVoxelData` 9 フィールド規約
Python・`.vxpart` バイナリ・C++ ランタイム間で以下の 9 フィールドを完全一致で保持する。
1. `coords` (`int16[N][3]`): ボクセル座標
2. `space_id` (`uint8[N]`): `0 = body_world`, `1 = arm_local_L`, `2 = arm_local_R`
3. `bone_id` (`uint8[N]`): 所属ボーン ID (`1..15`)
4. `mat_id` (`uint8[N]`): 材質 ID（AO 量子化ランプ選択用）
5. `bias` (`float32[N]`): 明暗シェーディングバイアス
6. `fixed_pal` (`uint8[N]`): AO 非依存の固定パレット番号（`0` の場合は `mat_id` ランプ適用）
7. `hide_coords` (`int16[M][3]`): 素体／下層パーツの非表示マスク座標
8. `hide_space_id` (`uint8[M]`): マスク対象空間 ID
9. `hide_bone_id` (`uint8[M]`): マスク対象ボーン ID（`255` で全ボーン対象）
""",
    ),
    (
        "runtime_binary_format.md",
        "独自ランタイムバイナリ形式（vxbin_v1.0）仕様",
        ".vxbase / .vxpart / .vxskel / .vxanim のヘッダ、CRC32 検証、ペイロード構造、実測サイズと破損耐性。",
        ["binary", "vxbin", "serialization", "crc32"],
        f"""# 独自ランタイムバイナリ形式（`{REV["binary_format_version"]}`）仕様

## 1. 設計意図
ゲーム実行時に Python 依存の `.npz` や大規模 JSON を直接パースする負荷と不整合を排除するため、リトルエンディアン・固定ヘッダ・CRC32 検証付きの独自コンテナ `vxbin_v1.0` を策定した。

## 2. 共通 16 バイトコンテナヘッダ
| オフセット | 型 | 内容 |
|---:|---|---|
| `0..3` | `char[4]` | Magic (`VXBS`: Base, `VXPT`: Part, `VXSK`: Skeleton, `VXAN`: Animation) |
| `4..5` | `uint16` | Format Version (`1`) |
| `6..7` | `uint16` | Flags (`0`) |
| `8..11` | `uint32` | Payload byte length |
| `12..15` | `uint32` | IEEE 802.3 CRC32 (payload 全体) |

## 3. 各ファイルの実測サイズ（`outputs/bin/`）
- `voxel_base3h_ref.vxbase`: `630,968` bytes（`63,088` ボクセル）
- `voxel_base3h_ref.vxskel`: `2,284` bytes（16 ボーン、親関係・ピボット・Rest 変換）
- `voxel_base3h_ref.vxanim`: `38,884` bytes（4 クリップ：`Idle`, `Walk`, `Dash`, `Jump`）
- `parts/*.vxpart`（24 パーツ合計）: `4,528.5 KB`（全 9 フィールド欠損なし）

## 4. 破損耐性テスト（`test_p3_runtime.cpp`）
`parse_vx_container()` において、(1) Magic 改竄、(2) 未対応 Version (`99`)、(3) ペイロード末尾 1 バイト反転による CRC32 不一致の 3 ケースすべてが例外送出で確実に拒否されることを自動テストで検証済み。
""",
    ),
    (
        "deterministic_rng_spec.md",
        "多言語決定論的乱数仕様（PCG32）",
        "Python / JavaScript / C++ の 3 言語で 1,000 シード完全一致を保証する PCG32 と整数重み抽選の厳密仕様。",
        ["rng", "pcg32", "determinism", "npc"],
        """# 多言語決定論的乱数仕様（PCG32）

## 1. 背景（P2.1 課題 2.2）
言語標準の PRNG（Python `random.Random`、JS `Math.random` / `Math.sin`、C++ `std::mt19937`）や浮動小数点重み和は、処理系差で同一シードから別キャラクターを生成してしまう。これを根絶するため、以下の完全決定論仕様を策定した。

## 2. アルゴリズム規約
1. **PRNG コア**: PCG32（`XSH-RR`）
   - 状態遷移: `state = (state * 6364136223846793005ULL + inc) & 0xFFFFFFFFFFFFFFFFULL`
   - ストリーム定数: `inc = ((stream << 1) | 1ULL) & 0xFFFFFFFFFFFFFFFFULL`（既定 `stream = 54`）
   - 初期化: `state = 0; next_u32(); state += initstate; next_u32();`
   - 出力: `xorshifted = ((oldstate >> 18) ^ oldstate) >> 27`, `rot = oldstate >> 59`, 右回転 `(xorshifted >> rot) | (xorshifted << ((-rot) & 31))`
2. **有界整数抽選 `next_bounded(bound)`**: 剰余バイアス除去（`threshold = (-bound) % bound` を棄却再試行）。
3. **整数重み抽選**: 浮動小数点重み `w` を `round(w * 10000)` の 64-bit 整数へ変換し、ASCII キー昇順に累積和をとって `next_bounded(total_weight)` で選択。
4. **競合回避ループ**: `incompatible_assets` 衝突時は最大 20 回リトライし、未解消なら決定論的フォールバックで競合スロットを `none` へ解除。

## 3. 検証結果
ゴールデンベクタ `tests/golden_vectors/npc_rng_1000.json`（自動職種 900＋明示職種 100、競合リトライ 51 件）に対し、Python / JavaScript (Node ESM) / C++17 (Release `-O3`) の **3 言語すべてで 1,000 / 1,000 完全一致**を達成した。
""",
    ),
    (
        "catalog_revision_spec.md",
        "コンテンツベース版管理仕様（8 識別子）",
        "ファイル更新日時やパスに依存しない SHA-256 コンテンツベース revision 算出規約と互換性判定ルール。",
        ["revision", "versioning", "sha256", "reproducibility"],
        f"""# コンテンツベース版管理仕様（8 識別子）

## 1. 8 識別子の分離定義
`scripts/core/revision.py` は正規化済みセマンティック JSON（キー昇順・最小区切り）およびソート済み非圧縮 NPZ 配列の SHA-256 先頭 16 桁（`base_revision` は Git Commit SHA 全文）から以下を算出する。

| 識別子 | 現行値 | 変化トリガー |
|---|---|---|
| `base_revision` | `{REV["base_revision"]}` | 正式素体リポジトリの更新 |
| `skeleton_revision` | `{REV["skeleton_revision"]}` | 16 ボーン定義・ピボット変更 |
| `animation_revision` | `{REV["animation_revision"]}` | 4 クリップのキーフレーム変更 |
| `catalog_revision` | `{REV["catalog_revision"]}` | 24 パーツの NPZ 造形・メタデータ変更 |
| `palette_revision` | `{REV["palette_revision"]}` | `configs/palette.json` 変更 |
| `npc_rules_revision` | `{REV["npc_rules_revision"]}` | `npc_profiles.json` / `color_harmonies.json` 変更 |
| `generator_version` | `{REV["generator_version"]}` | PCG32 抽選ロジック変更 |
| `binary_format_version` | `{REV["binary_format_version"]}` | `vxbin` コンテナ構造変更 |

## 2. セーブデータ・キャッシュ無効化ルール
- **MeshCache キー**: `catalog_revision` + `skeleton_revision` + 正規化パーツ ID 配列 + `lod_level`（`palette_revision` を含めないため、色変更でメッシュ再生成は発生しない）。
- **NPC シード再現性検証**: `catalog_revision` + `npc_rules_revision` + `generator_version` の 3 点が一致すれば、全プラットフォームで同一シードから同一 NPC が復元される。
""",
    ),
    (
        "composition_rules.md",
        "モジュラー合成ルールと Python/C++ 等価性",
        "優先度順適用、Hide マスク、4 合成方式、3D 局所 AO 量子化、A-pose 30.5° 変換の厳密ルール。",
        ["composition", "ao", "greedy-meshing", "equivalence"],
        """# モジュラー合成ルールと Python/C++ 等価性

## 1. 決定論的適用順序
選択パーツは `(priority, slot_id, asset_id)` の昇順でソートして適用する。各パーツでは必ず **Hide マスク適用 → ボクセル書き込み** の順で処理する。

## 2. 4 合成方式
- **Paint**: 既存占有セル（`owner > 0`）の `mat_id / bias / fixed_pal` のみ上書きし、形状とボーン所属を維持。
- **Overlay / Replace / Attachment**: `owner / mat_id / bias / fixed_pal` を書き込む（Replace は事前 Hide マスクと併用して下層を置換）。

## 3. 3D 局所 AO とパレット量子化
空間ごと（`body_world`, `arm_local_L`, `arm_local_R`）に占有場 `occ` へ 3D ボックスブラー（1 回目 `s1`、さらに 2 回計 3 回 `s3`）を適用し、`numpy.gradient` 厳密互換の有限差分法線 `ndotl` と `ao = clamp((s3 - 0.36) * 1.20, 0.0, 0.60)` から `shade = 0.55 * ndotl - ao + 0.16 + bias` を計算し、材質別 4 段ランプへ量子化する。`fixed_pal > 0` のセル（目・アクセント等）は量子化をスキップして固定番号を保持する。

## 4. Python vs C++ 等価性検証
`tests/golden_vectors/composition_golden.json` の全 36 ケース（素体＋24 パーツ単体＋6 プリセット＋5 NPC）で、C++ 実装は Python 実装と **総ボクセル数・ボーン別占有数・AO 後パレット合計値のすべてが誤差 0（`max_pal_sum_diff = 0`）で完全一致**した。
""",
    ),
    (
        "animation_compatibility.md",
        "アニメーション互換性と群衆最適化ガイド",
        "16 ボーン剛体スキニング、共通 4 クリップ維持、PoseCache (145 KB)、距離・画面サイズ間引きの実測指針。",
        ["animation", "skinning", "pose-cache", "throttling"],
        """# アニメーション互換性と群衆最適化ガイド

## 1. 骨格・スキニング不変条件
- Root を含む 16 ボーン階層、A-pose 30.5° レストポーズ、1 頂点 1 ボーンの剛体スキニングを維持する。
- メッシュ生成時に非 Root 15 ボーンごとに独立して Greedy Meshing を行うため、ボーン境界を跨ぐ三角形は構造上ゼロである。
- 正式 4 クリップ（`Idle`, `Walk`, `Dash`, `Jump`）は `.vxanim` に統合され、職種別クリップを追加しても外見パーツ資産を再生成する必要はない。

## 2. 群衆アニメーション最適化 A/B 実測（1,000 NPC, CaseC Dispersed）
| 最適化方式 | 評価 NPC / Frame | Anim Mean (ms) | Total CPU Mean (ms) | 備考 |
|---|---:|---:|---:|---|
| `EveryFrame_FK` | 1,000 | 0.7132 | 0.7504 | 全員毎フレーム FK 評価 |
| `DistanceThrottled_FK` | 2 | 0.1153 | 0.1545 | 距離帯で更新頻度を 1/2〜1/8 へ間引き |
| `ScreenSizeThrottled_FK` | 36 | 0.1502 | 0.1831 | 画面投影ピクセル高に基づく間引き |
| `PoseCached_O1` | 1,000 | 0.2999 | 0.3605 | 30Hz 量子化済み 16 ボーン行列テーブル（全 4 クリップ共有 **145 KB**）を O(1) 参照 |
| **`Hybrid_CullThrottlePose`（推奨）** | **27** | **0.0709（10.1 倍高速）** | **0.1352** | フラスタムカリング＋距離間引き＋PoseCache 併用 |
""",
    ),
    (
        "collision_audit_guideline.md",
        "高速衝突監査ガイドライン（P2.1 確定版）",
        "ペア別独立判定、adjacent_depth=2（骨格距離 > 2）の整合発見、偽陰性防止の運用規約。",
        ["collision", "audit", "validation", "p2.1"],
        """# 高速衝突監査ガイドライン（P2.1 確定版）

## 1. ペア別独立判定の必須要件
P2 実装では全ペア中の最大重複数 1 件のみを閾値判定していたため、閾値の低い別ペアの違反を見逃す偽陰性が存在した。P2.1 では `evaluate_pair_overlaps()` により、**全監査ペアを独立に閾値判定**し、`max_raw_overlap`（生重複数最大）と `worst_violation`（閾値超過量最大）を分離出力する。

## 2. 監査対象ペアの正式定義（本家 `audit_animation.py` 整合）
本家 `scripts/audit_animation.py`（`adjacent_depth = 2`）と整合させ、**骨格ツリー上のグラフ距離が 3 以上（`dist > 2`）の 12 ペア**を監査対象とする。
- **除外される近接ペア（`dist <= 2`）**: `Thigh_L|Thigh_R`（`Pelvis` 経由で距離 2）、`Forearm_L/R|Spine`（`UpperArm` 経由で距離 2）等。これらを誤って含めると、本家監査で 0 警告通過する正式素体・6 プリセットが大量偽陽性となる。
- **量子化スケール**: `70.0 vox/m`（1 セル = 1 ボクセル）。

## 3. 未検証組合せの透明性ルール
P2.1 拡張監査では全 20,160 通りのうち、直接検証 `333`・同値類保証 `1,332`（計 `1,665`）・定義済み非互換 `960`・**未検証 `17,535`** を明示出力し、未検証分を「合格済み」と混同しない運用を徹底する。
""",
    ),
    (
        "palette_runtime_guideline.md",
        "パレットランタイム設計ガイド（Strategy A/B/C/D）",
        "256x1 パレットの動的差し替え、色非依存メッシュ共有、OpenGL 3.3 texelFetch によるブリード防止。",
        ["palette", "shader", "instancing", "vram"],
        """# パレットランタイム設計ガイド（Strategy A/B/C/D）

## 1. 色変更とメッシュ構築の完全分離
ボクセル頂点は RGB 色ではなく **パレット番号（`0..255`）** のみを保持する。そのため、髪色・肌色・衣装色・装備色をランタイムで変更しても、ボクセル合成・Greedy Meshing・骨格バインドの再計算は一切不要である。

## 2. 4 方式の比較（1,000 NPC 時実測・試算）
| 方式 | 1,000 体 VRAM | インスタンシング維持 | 行間ブリード | 推奨用途 |
|---|---:|---|---|---|
| **A: 個別 256×1 テクスチャ** | 5,000 KB | **不可（分断）** | なし | 非推奨（単体プレビューのみ） |
| **B: 2D アトラス (`256×N`) + `texelFetch`** | **1,004 KB** | **可** | **なし（`texelFetch` 厳守）** | **OpenGL 3.3 / raylib 5.5 第一推奨** |
| **C: Texture Array (`GL_TEXTURE_2D_ARRAY`)** | 1,004 KB | 可 | なし | レイヤ上限 2,048 以内の OpenGL 3.3+ |
| **D: SSBO / UBO バッファテーブル** | 1,004 KB | 可 | なし | OpenGL 4.3+ / Vulkan / DX12 |

## 3. シェーダ実装上の必須注意点
Strategy B で通常の `texture()` + `GL_LINEAR` を使うと、隣接 NPC のパレット行と色が滲む（行間ブリード）。必ず `GL_NEAREST` かつ整数座標サンプリング `texelFetch(uPaletteAtlas, ivec2(palIdx, paletteRow), 0)` を使用すること（`runtime/shaders/voxel_crowd_instanced.fs` に実装済み）。
""",
    ),
    (
        "mesh_cache_guideline.md",
        "MeshCache 設計・高速化・メモリ予算ガイド",
        "色非依存キー、ボーン別タイト AABB による 19.4 倍高速化、CaseC 1,000 体での VRAM 膨張対策。",
        ["mesh-cache", "greedy-meshing", "vram", "lru"],
        """# MeshCache 設計・高速化・メモリ予算ガイド

## 1. キャッシュキー規約
`MeshCacheKey = (normalized_sorted_part_ids, lod_level, lod_strategy)`。パレットや色情報はキーから除外するため、同形状・異色のキャラクターは 100% キャッシュヒットする（Case B 1,000 体で Mesh VRAM `1,114.9 MB → 1.1 MB`、-99.9%）。

## 2. ボーン別タイト AABB 最適化（670 ms → 34.6 ms）
初期実装では 15 ボーンすべてに対し毎回 `96×96×114` 全域を Greedy Meshing していたため 1 体約 670 ms を要した。各ボーンの占有 AABB を 1 パス抽出し部分ボリュームのみをメッシュ化＋`box_blur_3d` の分岐除去を行った結果、**出力ビット完全一致のまま 34.6 ms（約 19.4 倍高速化）**を達成した。

## 3. Case C 1,000 体での実測教訓と運用予算
全ランダム 1,000 体では `718` 種のユニーク形状が生じ、全 LOD 先行生成を行うと VRAM `1,164.7 MB`・構築 `61.95 s` に達する。実戦ゲームでは以下を標準構成とする。
- **形状アーキタイプ上限**: 街単位で `32〜64` 形状にプール制限し、パレット（Strategy B）で見た目の多様性を確保（Mesh VRAM **57〜114 MB**）。
- **遅延 LOD 生成 + LRU 上限**: 遠景は LOD2（`3.75 ms / 191 KB`）のみ先行生成し、近接時のみワーカースレッドで LOD1/LOD0 を生成、LRU 上限を `128〜256 MB` に設定。
""",
    ),
    (
        "crowd_rendering_playbook.md",
        "群衆描画プレイブック（R0〜R4 選定指針）",
        "10 / 50 / 100 / 500 / 1,000 体スケールにおける描画方式 R0〜R4 のドローコール・三角形数・CPU 時間の実測指針。",
        ["crowd", "instancing", "draw-calls", "playbook"],
        """# 群衆描画プレイブック（R0〜R4 選定指針）

## 1. 描画方式 R0〜R4 の定義
- **R0 (Baseline Individual)**: P2 ベイク済み GLB そのまま（1 体 = 15 ボーンプリミティブ = 15 DC、メッシュ非共有）。
- **R1 (Shared Resources)**: 色非依存 `MeshCache` で形状共有（DC は 15×N のまま）。
- **R2 (Batched Merged)**: 1 キャラクターの 15 ボーンを 1 VBO/IBO（`aBoneIndex` 属性付き）へ統合＋Strategy B パレット（1 体 = 1 DC）。
- **R3 (GPU Instanced)**: 同一形状メッシュを 1 DC で一括インスタンス描画（`PersistentInstanceBuffer` 相当、インスタンス属性に `paletteRow` と `poseOffset`）。
- **R4 (Hybrid LOD + Culling + PoseCache)**: R3 にフラスタム＆距離カリング、LOD0/1/2 自動切替、アニメーション間引き＋PoseCache を統合。

## 2. スケール別推奨構成（実測根拠）
- **〜50 体（イベント・パーティ・小規模戦闘）**: `R2` または `R3`（LOD0 固定で十分、Draw Calls `<= 50`）。
- **100〜250 体（街・拠点）**: `R3` または `R4` + 形状プール 32〜64 種 + Strategy B パレット。
- **500〜1,000 体（大規模箱庭・戦場群衆）**: **`R4_HybridLOD` 必須**。1,000 体 Case C Dispersed 実測で Draw Calls `15,000 → 336`（64 アーキタイプ制限なら `<= 64`）、描画三角形数 `10.14M → 865,916 (-91.5%)`、CPU 平均 **`0.0478 ms`** を達成。
""",
    ),
    (
        "lod_generation_guideline.md",
        "LOD0 / LOD1 / LOD2 自動生成ガイドライン",
        "5 種のボクセル粗視化方式比較、FeaturePreserving 推奨根拠、32/64/96/128px 視覚評価に基づく切替閾値。",
        ["lod", "coarsening", "silhouette", "visual-quality"],
        """# LOD0 / LOD1 / LOD2 自動生成ガイドライン

## 1. 5 方式比較と推奨方式（6 プリセット平均実測）
`LOD0`（10,101.7 tris, 1,085.1 KB）に対し、2×2×2 粗視化（LOD1）および 4×4×4 粗視化（LOD2）を 5 方式で評価した。
- **推奨方式**: **`FeaturePreserving`**
  - **LOD1**: `4,324.7 tris`（**-57.2%**）、`464.6 KB`、`10.21 ms`
  - **LOD2**: `1,783.3 tris`（**-82.4%**）、`191.6 KB`、`3.75 ms`
- **採用理由**: `SimpleCoarsen` や `MajorityMaterial` では 1〜2 vox 幅の目（パレット `24..31`）やアクセント（`40..43`, `52..58`）が肌色に飲まれて消失しやすいが、`FeaturePreserving` は特徴色ボクセルを優先残存させることで、わずか `+34〜65 tris` のコストで遠距離での顔認識性を維持する。
- **接地保証**: 全方式・全プリセットで `foot_y_min = 0.0000 m` を厳密維持。

## 2. 画面高さベース推奨切替閾値（`previews/p3_lod_scales_32_64_96_128.png` 評価）
- **LOD0**: 画面高さ `> 72 px`（ヒステリシス `64〜80 px`）
- **LOD1**: 画面高さ `36〜72 px`（64px 表示では LOD0 と視覚的にほぼ同等）
- **LOD2**: 画面高さ `< 36 px`（32px 表示でシルエット・髪色・衣装色を明瞭維持）
""",
    ),
    (
        "benchmark_protocol.md",
        "ベンチマーク計測プロトコルと再現手順",
        "Release (-O3) ビルド、ウォームアップ・60 フレーム計測、実測値と理論推定値の分離規約。",
        ["benchmark", "protocol", "metrics", "reproducibility"],
        """# ベンチマーク計測プロトコルと再現手順

## 1. 再現コマンド（Linux / g++ 12.2.0）
```bash
# 1. P2.1 Python 回帰テスト + JS 1,000 シード検証
python3 tests/python/test_p2_1_regressions.py
node tests/javascript/test_rng_1000.mjs

# 2. C++17 単体・バイナリ・3 言語 RNG・Python vs C++ 合成等価性テスト
make test

# 3. Release (-O3) 群衆・LOD・アニメーション・ソフトラスタライザ計測
make bench

# 4. CSV 集計と PNG 視覚比較シート生成
python3 scripts/analyze_p3_benchmarks.py
```

## 2. 計測条件規約
- コンパイルフラグ: `-std=c++17 -O3 -Wall -Wextra`（Debug 計測は禁止）。
- 各条件で **10 フレームウォームアップ＋60 フレーム計測**を行い、`mean / median / p95 / p99` を `benchmarks/raw/*.csv` に保存。
- **厳格区分**: (1) CPU 論理・更新実測、(2) CPU ソフトウェアラスタライザ実測（`640×360` 幾何検証用）、(3) 実機 GPU 理論見積の 3 者を絶対に混同しない。
""",
    ),
    (
        "integration_guide.md",
        "本家リポジトリ・Windows MSVC (raylib 5.5) 統合ガイド",
        "pixel-to-voxel-pipeline の viewer/ への組み込み手順、CMakeLists.txt、シェーダ属性マッピング、未実行項目の明記。",
        ["integration", "raylib", "opengl33", "windows", "msvc"],
        """# 本家リポジトリ・Windows MSVC (raylib 5.5) 統合ガイド

## 1. 既存 `viewer/src/voxel_instancing.h` との接続
本家リポジトリの `PersistentInstanceBuffer` / `InstanceAttribBuffer`（`location 10..13` インスタンス行列、`location 14` per-instance `vec4`）と、`runtime/shaders/voxel_crowd_instanced.{vs,fs}` は属性レイアウトを完全整合させている。
- `location 0`: `aPos` (`vec3`, メートル単位 Y-up)
- `location 1`: `aNormal` (`vec3`)
- `location 2`: `aPalBone` (`vec2`, `x = palette_index (0..255)`, `y = bone_index (0..15)`)
- `location 10..13`: `aInstanceModel` (`mat4`)
- `location 14`: `aInstanceData` (`vec4`: `x = paletteRow`, `y = poseRowOffset`, `z = lodFade`, `w = flags`)

## 2. Windows MSVC ビルド手順（注：本 Linux VM 上では未実行）
本検証環境は Linux VM のため、Windows MSVC ビルドおよび実機 GPU FPS 計測は未実行である。Windows 環境では以下でビルド・統合する。
```powershell
cmake -B build -G "Visual Studio 17 2022" -A x64 -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release
.\\build\\Release\\test_p3_runtime.exe .
.\\build\\Release\\crowd_benchmark.exe .
```
raylib 5.5 へ組み込む際は、`runtime/include/*.hpp` をヘッダオンリーでインクルードし、`CharacterMesh` の頂点・インデックス配列を `rlLoadVertexArray` / `rlLoadVertexBuffer` へ転送、`PaletteRuntime` の 2D アトラス（`256 × N`, `PIXELFORMAT_UNCOMPRESSED_R8G8B8A8`, `TEXTURE_FILTER_POINT`）を `uPaletteAtlas` にバインドする。
""",
    ),
    (
        "known_limitations.md",
        "既知の制約と未解決課題",
        "ハードウェア GPU 実測未実施、CaseC 無制限ランダム時の VRAM 膨張、P2 未検証組合せ 17,535 件などの正直な記録。",
        ["limitations", "risks", "honesty"],
        """# 既知の制約と未解決課題

1. **実機 GPU / Windows MSVC 未実行**: 本環境は GPU 非搭載の Linux VM であるため、Windows MSVC コンパイルおよび RTX 3070 等の実機 GPU での FPS 実測は未実施。`software_rasterizer.csv` は CPU ソフトラスタライザ計測であり GPU 性能の代替ではない。
2. **Case C 無制限ランダム生成時の VRAM 膨張**: 1,000 体をアーキタイプ制限なしで生成し全 3 LOD を先行ビルドすると、Mesh VRAM が `1,164.7 MB`、初回構築が `61.95 s` に達する。実戦投入には形状アーキタイプ上限（32〜64 種）＋非同期遅延 LOD 生成が必須である。
3. **P2 拡張組合せの未検証残余**: 全 20,160 通りのうち `17,535` 通りは未検証のまま残存している（論理カバー `1,665`、非互換 `960`）。新規パーツ追加時は代表サンプリング監査を継続する必要がある。
4. **剛体スキニングの表現限界**: 1 頂点 1 ボーン剛体バインドのため、ロングスカートやマントなど複数ボーンを滑らかに跨ぐ布表現は別途パーツ分割または揺れ物ボーン拡張が必要。
""",
    ),
    (
        "failed_experiments.md",
        "失敗事例・発見したバグ・改善履歴",
        "P2.1 衝突ペア誤追加による 648 件偽陽性、初期 C++ Greedy Meshing 670ms タイムアウト、mini_json ダングリング参照などの記録。",
        ["failures", "postmortem", "debugging", "lessons"],
        """# 失敗事例・発見したバグ・改善履歴

1. **失敗 1：P2.1 衝突監査ペアへの近接ボーン誤追加（648 / 972 件失敗）**
   - **経緯**: `_COLLISION_PAIRS` に含まれていた `Thigh_L|Thigh_R` と `Forearm_L/R|Spine` をそのまま高速監査へ追加したところ、本家 `audit_animation.py` で全 6 プリセットが 0 警告通過するにもかかわらず、P1 972 通りのうち 648 通りが超過 40〜53 セルで失敗した。
   - **原因と解決**: 本家 `audit_animation.py` の `adjacent_depth = 2`（骨格グラフ距離 `> 2` のみ監査）を確認し、`AUDIT_COLLISION_PAIRS` を距離 `> 2` の 12 ペアへ正式統一することで解決。
2. **失敗 2：初期 C++ Greedy Meshing の 670 ms ボトルネックとベンチマークタイムアウト**
   - **経緯**: 初回 `make bench` が 590 秒でタイムアウト。1 体あたり約 `670 ms` かかっていた。
   - **原因と解決**: 15 ボーンそれぞれで毎回 `96×96×114` 全域を走査していたことが原因。ボーン別タイト AABB 切り出しと `box_blur_3d` 内側分岐除去により、出力ビット完全一致のまま **`34.6 ms`（約 19.4 倍高速化）** へ改善した。
3. **失敗 3：`mini_json.hpp` の一時文字列ダングリング参照**
   - **経緯**: `JsonParser p(ss.str());` が一時オブジェクトへの参照を保持して初回テスト時に `JSON parse error at pos 0` で異常終了。
   - **解決**: `std::string content = ss.str(); JsonParser p(content);` へ修正し解消。
4. **失敗 4：Node.js ESM インポートエラー**
   - **経緯**: `viewer/deterministic_rng.js` を `tests/javascript/test_rng_1000.mjs` から読み込んだ際、ESM モジュール宣言不足で失敗。
   - **解決**: `viewer/package.json`（`{"type": "module"}`）を追加し、1,000 / 1,000 一致検証を通過。
""",
    ),
    (
        "agent_handoff.md",
        "次期開発・コーディングエージェント向け引き継ぎ仕様",
        "次フェーズ（P4: 実機 GPU 統合・非同期メッシュ生成・職種別アニメーション拡張）へ即座に着手するためのチェックリスト。",
        ["handoff", "agent", "p4", "roadmap"],
        f"""# 次期開発・コーディングエージェント向け引き継ぎ仕様

## 1. 絶対不変条件（変更禁止）
- 正式素体 `voxel_base3h_ref`（`70 vox/m`, `112 vox`, `96×96×114`, 16 ボーン, A-pose 30.5°, 256×1 パレット）
- 凍結ベースライン `baseline/p1/`, `baseline/p2/` およびスタンドアロン `p2_1/` は上書き禁止
- 参照 Commit SHA: `{REV["base_revision"]}`

## 2. 現行検証コマンド（変更後は必ず全通過させること）
1. `python3 tests/python/test_p2_1_regressions.py`（4/4 PASS）
2. `node tests/javascript/test_rng_1000.mjs`（1,000/1,000 PASS）
3. `make test`（C++17 バイナリ検証・1,000/1,000 RNG・36/36 Python vs C++ 合成完全一致）

## 3. 次期フェーズ（P4）推奨タスク優先順位
1. **Windows MSVC + raylib 5.5 実機 GPU 統合・実測 FPS 採取**: `runtime/shaders/voxel_crowd_instanced.{{vs,fs}}` と本家 `voxel_instancing.h` を接続し、RTX 3070 等の実機 GPU で 100 / 500 / 1,000 体のフレームタイムを実測する。
2. **形状アーキタイププール（32〜64 種）＋非同期ワーカースレッド LOD 生成**: Case C 1,000 体での初期ロード `61.95 s` と VRAM `1.16 GB` を、実戦目標（`< 2 s` / `< 128 MB`）へ落とし込む。
3. **職種別アニメーションクリップ拡張**: `.vxanim` 形式は任意クリップ数に対応済みのため、剣振り・詠唱・採掘等のモーションを独立追加し `PoseCache` へ自動登録する。
""",
    ),
]

index_entries = []
for fname, title, summary, tags, body in DOC_SPECS:
    (DOCS / fname).write_text(body.strip() + "\n", encoding="utf-8")
    index_entries.append({
        "file": f"docs/{fname}",
        "title": title,
        "summary": summary,
        "tags": tags,
    })

knowledge_index = {
    "schema_version": "1.0",
    "project": "character_creator_p3",
    "revisions": REV,
    "reports": [
        {"file": "research_report_p2_1.md", "title": "P2.1 追補修正研究レポート"},
        {"file": "research_report_p3.md", "title": "P3 C++17 ランタイム統合・群衆描画・最適化研究レポート"},
    ],
    "documents": index_entries,
    "benchmarks": {
        "raw": [
            "benchmarks/raw/lod_study.csv",
            "benchmarks/raw/crowd_scaling.csv",
            "benchmarks/raw/animation_opt.csv",
            "benchmarks/raw/software_rasterizer.csv",
            "benchmarks/raw/palette_strategies.csv",
        ],
        "summaries": [
            "benchmarks/summaries/p3_benchmark_summary.json",
            "benchmarks/summaries/p3_benchmark_summary.md",
        ],
    },
    "previews": [
        "previews/p3_lod_scales_32_64_96_128.png",
        "previews/p3_crowd_comparison.png",
    ],
}
(ROOT / "knowledge_index.json").write_text(
    json.dumps(knowledge_index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
)

readme = f"""# Character Creator P2.1 + P3：C++17 モジュラーボクセルキャラクターランタイム・群衆描画・最適化研究

正式 3 頭身ボクセル素体 `voxel_base3h_ref`（参照 Commit: `{REV["base_revision"]}`）に対する P2.1 追補修正および P3 C++17 ランタイム統合・群衆描画最適化の研究成果パッケージです。

## 主要レポート・ドキュメント
- **P2.1 研究レポート**: `research_report_p2_1.md`（外部レビュー 5 指摘の修正・回帰検証）
- **P3 研究レポート**: `research_report_p3.md`（独自バイナリ `vxbin_v1.0`、C++17 ランタイム、LOD0〜2、R0〜R4 群衆実測）
- **技術ドキュメント体系（17 文書）**: `docs/` および `knowledge_index.json`

## クイック検証コマンド（Linux / g++ 12.2.0）
```bash
python3 tests/python/test_p2_1_regressions.py   # P2.1 回帰テスト (4/4 PASS)
node tests/javascript/test_rng_1000.mjs        # JS PCG32 1,000 シード一致テスト
make test                                      # C++17 ビルド + バイナリ検証 + 3言語RNG + 36ケース合成完全一致
make bench                                     # Release (-O3) 全ベンチマーク実行
python3 scripts/analyze_p3_benchmarks.py       # 集計 & PNG 視覚比較シート生成
```

## ディレクトリ構成
- `baseline/p1/`, `baseline/p2/`: 凍結ベースライン比較資料
- `p2_1/`: P2.1 追補修正スタンドアロン成果物
- `runtime/include/`, `runtime/shaders/`: C++17 ランタイム（12 責務分離）＋ OpenGL 3.3 / raylib 5.5 シェーダ
- `apps/crowd_benchmark/`: Release 群衆ベンチマーク＆ソフトラスタライザ検証アプリ
- `outputs/bin/`: `vxbin_v1.0` ランタイムバイナリ（`.vxbase`, `.vxskel`, `.vxanim`, 24 `.vxpart`）
- `tests/`: Python / JavaScript / C++ 自動テスト＆ゴールデンベクタ
- `benchmarks/raw/`, `benchmarks/summaries/`: 実測生 CSV および集計サマリー
- `previews/`: LOD 32/64/96/128px 比較シートおよび 10/50/100 体群衆描画 PNG
- `docs/`: 17 種の独立技術仕様書・プレイブック
"""
(ROOT / "README.md").write_text(readme, encoding="utf-8")

manifest = {
    "package_id": "character_creator_p3",
    "phase": "P2.1 + P3",
    "upstream_repo": "https://github.com/hal508986-crypto/pixel-to-voxel-pipeline",
    "upstream_commit_sha": REV["base_revision"],
    "upstream_tree_sha": "ab0d8f508cca86316e00ebf30791e0cfdb66000c",
    "revisions": REV,
    "verification_status": {
        "p2_1_regressions": "4/4 PASS",
        "p2_1_validation_overall_pass": True,
        "rng_3lang_1000_seeds": "1000/1000 PASS (Python == JS == C++, 51 conflict-retry matched)",
        "cpp_vs_python_composition": "36/36 PASS (max_pal_sum_diff = 0)",
        "binary_corruption_rejection": "PASS (magic / version / CRC32)",
        "linux_release_o3_benchmarks": "EXECUTED (benchmarks/raw/*.csv)",
        "windows_msvc_and_hardware_gpu_fps": "NOT_EXECUTED_ON_LINUX_VM",
    },
    "doc_count": len(DOC_SPECS),
}
(ROOT / "manifest.json").write_text(
    json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
)
print(f"Generated {len(DOC_SPECS)} docs + knowledge_index.json + README.md + manifest.json successfully.")
