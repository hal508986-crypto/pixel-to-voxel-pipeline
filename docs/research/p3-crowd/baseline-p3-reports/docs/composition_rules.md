# モジュラー合成ルールと Python/C++ 等価性

## 1. 決定論的適用順序
選択パーツは `(priority, slot_id, asset_id)` の昇順でソートして適用する。各パーツでは必ず **Hide マスク適用 → ボクセル書き込み** の順で処理する。

## 2. 4 合成方式
- **Paint**: 既存占有セル（`owner > 0`）の `mat_id / bias / fixed_pal` のみ上書きし、形状とボーン所属を維持。
- **Overlay / Replace / Attachment**: `owner / mat_id / bias / fixed_pal` を書き込む（Replace は事前 Hide マスクと併用して下層を置換）。

## 3. 3D 局所 AO とパレット量子化
空間ごと（`body_world`, `arm_local_L`, `arm_local_R`）に占有場 `occ` へ 3D ボックスブラー（1 回目 `s1`、さらに 2 回計 3 回 `s3`）を適用し、`numpy.gradient` 厳密互換の有限差分法線 `ndotl` と `ao = clamp((s3 - 0.36) * 1.20, 0.0, 0.60)` から `shade = 0.55 * ndotl - ao + 0.16 + bias` を計算し、材質別 4 段ランプへ量子化する。`fixed_pal > 0` のセル（目・アクセント等）は量子化をスキップして固定番号を保持する。

## 4. Python vs C++ 等価性検証
`tests/golden_vectors/composition_golden.json` の全 36 ケース（素体＋24 パーツ単体＋6 プリセット＋5 NPC）で、C++ 実装は Python 実装と **総ボクセル数・ボーン別占有数・AO 後パレット合計値のすべてが誤差 0（`max_pal_sum_diff = 0`）で完全一致**した。
