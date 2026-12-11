# Single-Agent Control 最終レポート（3ラウンド反復改善）

## 1. 実験条件と成果物
- **群**: 比較対照群（Single-Agent Control：独立評価者なし・単独エージェントによる3ラウンド自己評価・自己修正）
- **対象クリップ**: `Idle` (48f loop), `Walk` (24f loop), `Dash` (16f loop), `Jump` (28f non-loop), 24fps
- **不変条件**: 骨格（16ボーン）・造形（15プリミティブ, 17,188頂点, 8,594三角形）・剛体スキニング・バインドポーズを完全に維持
- **最終成果物**:
  - `exp/single_agent_ctrl/final/voxel_base3h_ref.glb`
  - `exp/single_agent_ctrl/final/analysis/` (`audit_full.json`, `khronos_report.json`, `telemetry.json`)
  - `exp/single_agent_ctrl/final/renders/` (5視点コンタクトシート・ボーン重ね・3視点GIF・オニオンスキン・テレメトリグラフ)
  - 中間記録: `iter1/`, `self_review_iter1.md`, `iter2/`, `self_review_iter2.md`

## 2. 必須ゲート検証結果（Final）

| ゲート項目 | 基準 | Final 結果 | 判定 |
|---|---|---|---|
| Khronos `gltf-validator` | 0 errors / 0 warnings | **0 errors / 0 warnings / 0 infos** | **PASS** |
| `structural_invariance` | `pass = true` | **`pass = true`** (16 joints, 15 primitives, 0 non-rigid verts) | **PASS** |
| `audit_animation` | 0 errors / 0 warnings | **0 errors / 0 warnings** (1 info: Idle auto_hold) | **PASS** |

## 3. 3ラウンドの定量推移（Baseline → Iter 1 → Iter 2 → Final）

| 指標 | Baseline | Iter 1 | Iter 2 | Final (Iter 3) | 改善効果 |
|---|---|---|---|---|---|
| **audit_animation (err / warn)** | 3 / 2 | 0 / 4 | 0 / 0 | **0 / 0** | 全エラー・警告ゼロ化 |
| **Idle** stationary slip (vox) | 1.5093 | 0.0001 | 0.0001 | **0.0001** | -99.99%（完全接地ロック） |
| **Idle** loop_seam vel jump (°/f) | 0.061 | 0.065 | 0.073 | **0.073** | 極小維持 |
| **Walk** belt speed (m/s) | -0.2826 (逆行) | +0.5143 | +0.4955 | **+0.4963** | 正常な前進ベルト速度へ修正 |
| **Walk** max cum belt slip (vox) | 23.9126 | 0.2874 | 1.5966 | **0.2270** | **-99.05%** |
| **Walk** loop_seam vel jump (°/f) | 8.802 | 9.482 | 4.879 | **5.760** | -34.6% |
| **Walk** max ang vel (°/f) | 12.246 | 12.313 | 13.398 | **13.218** | 適正範囲維持 |
| **Dash** belt speed (m/s) | 1.6291 | 1.4188 | 1.3473 | **1.3516** | 3頭身脚長に適合 |
| **Dash** max cum belt slip (vox) | 20.3583 | 0.0904 | 0.0992 | **0.0945** | **-99.54%** |
| **Dash** self-collision pairs | 0 | 3 pairs | 0 | **0** | Iter 2で完全解消 |
| **Dash** loop_seam vel jump (°/f) | 18.902 | 38.181 | 11.390 | **11.119** | -41.2% |
| **Dash** max ang vel (°/f) | 23.630 | 58.368 | 26.099 | **26.464** | Iter 1スパイクを解消 |
| **Jump** stationary slip (vox) | 8.2672 | 1.8941 | 0.0001 | **0.0001** | **-99.999%**（完全接地ロック） |
| **Jump** max ang vel (°/f) | 49.447 | 55.375 | 36.876 | **24.731** | **-50.0%** |
| **Jump** snaps count | 2 | 2 | 1 | **0** | **全クリップ snaps = 0 達成** |

## 4. 各ラウンドの主な技術的変更点

- **Iter 1（IK基盤・物理軌道導入）**:
  - `build_voxel_base3h_ref.py` のオイラー角→クォータニオン変換仕様に厳密一致する逆算付き2ボーン解析的IKソルバーを構築。
  - `Idle` / `Jump` 接地区間の足底完全ロック、`Walk` / `Dash` の仮想ベルト速度一定スタンスIK、および `Jump` の二次放物線滞空を導入。
  - これにより `audit_animation` の errors を 3→0 へ解消し、歩行・走行のベルト滑りを 98% 以上削減したが、`Dash` で脚交差時の自己衝突（3ペア）と `loop_seam` 警告（38.18°/f）、`Jump` で離陸時の腕角速度スパイク（55.4°/f）と離陸境界1fの滑り（1.89 vox）が課題として顕在化した。
- **Iter 2（警告ゼロ化・姿勢改善・軌道連続化）**:
  - `Dash`: 足幅・膝ヨー・スイング脚のわずかな外側クリアランスと `lift` 適正化（7.6 vox）、C1連続 paw-back Hermite 軌道により、自己衝突 0・`loop_seam` 11.39°/f・最大角速度 26.1°/f を達成。
  - `Jump`: f8 の離地クリアランス確保により静止滑りを `0.0001 vox` に解消し、腕振り上げ区間を分散して最大角速度を 36.9°/f へ低減。
  - `Idle` / `Walk`: 骨盤基準高さを引き上げて中腰感を解消。これにより Iter 2 で全必須ゲート PASS を達成。
- **Iter 3 / Final（最終品質研磨）**:
  - `Walk`: スイング離地初動（f1, f13）の高度を `sin^1.18` で確保し、ベルト滑り残差を `1.597 → 0.227 vox` へ再低減。
  - `Jump`: 運動連鎖（骨盤・胸郭の起こしと腕振り上げの位相分散）と頂点高度の適正化（+13.2 vox）により、最大角速度を `36.9 → 24.7°/f` へ低減し、`snaps = 0`（全4クリップでスナップゼロ）を完全達成。
  - `Dash`: 着地初動ピッチの穏やか化と腕位相整理により `loop_seam = 11.12°/f`・ベルト滑り `0.0945 vox`・自己衝突 `0` を安定維持。
