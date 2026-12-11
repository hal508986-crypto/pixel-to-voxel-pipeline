# モジュラーアセット仕様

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
