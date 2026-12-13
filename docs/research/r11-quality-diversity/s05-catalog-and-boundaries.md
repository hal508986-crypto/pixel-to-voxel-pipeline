# R11-S05 — カタログ・失敗モード検証・R01/R06 境界

## カタログ／比較ビューワー
`python -m research.r11_qd.qd.cli catalog --category <c> --run-dir outputs/qd/<c> --out outputs/qd/catalog/<c>.html`（単一HTML・外部依存なし・生成物は gitignore）。
- 方式間の複数 seed 平均±標準偏差表、同一 seed の Archive ヒートマップ並列、Elite サムネイル一覧（Fitness/セル/BD 並び替え）、不合格・生成失敗の実例（理由付き）。
- **選定 → 再出力**: サムネイルをクリックして選び `selection.json` を保存 → `qd export --category <c> --selection selection.json --out <dir>` でレシピから再生成し既存経路で GLB 出力＋Khronos 検証。遺伝子型を手で編集したレシピも再生成できる（`content_hash` は変わる）。
- サムネイルは簡易等角表示で実機の見た目ではない。実機確認は `quarter_viewer --lineup`（S03/S04 で実施）。
- 観察例（井戸）: 有効率は MAP-Elites 0.96 に対し Random 0.87 / Quality-Max 0.79。**有効領域が狭い生成器では MAP-Elites の優位が出る（Coverage は同等）**。BD の `bbox_w` が整数刻みで縞状のヒートマップになる（空セルは到達不能の意味ではない）。

## 失敗モード実測（`python -m research.r11_qd.failure_modes`、片手剣）
| 失敗モード | 実測 | 対策 |
| --- | --- | --- |
| 色違い水増し | 100形状×3パレット = 300 体。色込みハッシュでは 300 種、形状ハッシュでは 100 種（3倍の水増し） | 形状ハッシュ・シルエット距離で重複判定。パレットは遺伝子・BD に含めない |
| 孤立ノイズ | 60個の孤立 1 voxel を散布 → 連結成分 47・Fitness 0.98→0.11・ゲート不合格（`DISCONNECTED`）。代理指標（表面積比＋色境界）は 1.57→1.82 と**上昇（攻略成立）** | ハードゲート（連結率）で Archive 登録前に棄却。BD は外れ値に頑健な指標を優先 |
| 高次元疎化 | 同一300評価で 2D(100セル) は Coverage 0.75、4D(1296セル) は 0.13（Elite 171） | BD は 2 次元を基本とし、増やす場合は予算とセル数を併記 |
| 評価器較正 | 既存ビルダーの既定出力が全ゲート合格・高 Fitness になることをテスト化（S02/S03） | プロファイルを較正してから探索 |

## R01 / R06 との接続境界（どちらも未マージでも単独動作）
- **R01（Voxel IR 生成器）**: `GeneratorAdapter`（`param_space()` / `generate(vector, seed) -> VoxelAsset` / `recipe()`）を実装する薄いアダプタを書き `registry.CATEGORIES` に登録するだけで接続できる。`recipe()` は宣言的な辞書（生成器ID・版・遺伝子型・デコード済みパラメータ・seed）を返し、IR への橋渡しに使う。IR 側の具体的な API は R01 の実装担当と合意が必要（本ブランチでは固定しない）。
- **R06（品質ゲート）**: `QualityEvaluator.evaluate(asset, features) -> QualityReport` を満たす実装を差し替える。探索中は安価な `LightweightQualityEvaluator`（約 1 ms）を使い、**精密ゲートは探索後の代表候補（`export` / `mount` 後）にのみ適用**する。全候補への強制はしない。`QualityReport` は `passed_hard_gates` / `fitness` / `gate_results` / `failure_reasons` を持ち、R06 の結果へ写像できる。
- 現状の精密ゲートは `export_asset`（Khronos・法線）と `mount_and_audit`（骨境界・剛体・素体監査）で、既存コードのみを利用。

## 導入・無効化・ロールバック
- 追加は `research/r11_qd/` と docs のみ。本家 `scripts/` への変更は、既定出力が不変の任意引数追加（`procedural_tree` / `procedural_props` / `procedural_slime`、SHA 固定テストあり）のみ（`scipy` 依存は `research/r11_qd/requirements.txt` へ分離）。ロールバックは `research/r11_qd/` の削除と当該引数の差分の revert で完結し、既存ビルダー・GLB 経路・HD-2D・群衆には影響しない。

## 未達・未検証（正直な記録）
- 人間による審美評価・ブラインドレビューは未実施（ビューワーは評価用の素材を提供するのみ）。
- CMA-ME / CMA-MAE / Novelty / CVT は未実装（Random との差が小さく必要性が示されなかったため）。有効領域が狭い生成器での再検討余地あり。
- 樹木・井戸は 300 評価に約 35 秒（初期目標 15 秒は未達）。並列化は未実施。
- 正式素体は片手剣の装着のみ。モジュラーパーツ（髪・背中等）や種族別モンスターの骨格・ソケット接続は規格未確定のため未着手。モンスターは静的プロキシのみ。
- 研究資料の全318 Elite の再生成は、研究側の保存精度により 714/725 に留まった（S00）。本実装は量子化済み遺伝子型で再生成一致をテスト化。
